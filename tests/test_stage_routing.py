"""Per-stage model routing for the owner's measurement builds (the owner, 2026-11-30; omni_prod/stage_routing.py).

Real RoutedModelGateway (the real `_route`, the real ranking, the real budget authorization), the real
`worker_tasks.bind_model_budget_to_reservation` and the real flag/account gate. Only the provider's answer is a double.
The catalog entries are shaped like the real ones: Opus and Fable enrolled with a placeholder quality of 1, far below every
task's mandatory floor, so without the plan nothing ever routes to them.
"""
from __future__ import annotations

import base64
import io
import json
import os
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_agents import RepairAgent
from omni_prod.autonomous_core import AutonomousProductEngine
from omni_prod.design_review import install_design_critic
from omni_prod.model_catalog import CatalogModel
from omni_prod.model_gateway import ModelEndpoint, ModelGatewayError, ModelHTTPError
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import ModelOption, RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.visual_qa import VisualQAExecutor

OWNER = 'usr_GCWlMxENgr9vpwph'
FABLE, OPUS, SONNET = 'anthropic-claude-fable-5-2', 'anthropic-claude-opus-5-5', 'anthropic-claude-sonnet-5-5'
GEMINI_FLASH = 'gemini-3-8-flash'
OPUS_5_6, SONNET_5_6 = 'anthropic-claude-opus-5-6', 'anthropic-claude-sonnet-5-6'


def _model(name, model, quality, inp, out, max_out):
    return CatalogModel(endpoint=ModelEndpoint(name=name, base_url='https://x.invalid', model=model, api_key='k', external=True,
                                               api_style='anthropic'),
                        option=ModelOption('anthropic', model, quality, 1000, Decimal(inp), Decimal(out)),
                        max_output_tokens=max_out, api_key_env='K')


def _catalog(with_fable=True, with_opus=True):
    out = [_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', 64000),
           _model(GEMINI_FLASH, 'gemini-3.8-flash', 1, '0.75', '3.75', 32768),
           _model(OPUS_5_6, 'claude-opus-5-6', 1, '4', '20', 64000), _model(SONNET_5_6, 'claude-sonnet-5-6', 1, '2', '10', 64000)]
    if with_opus:
        out.append(_model(OPUS, 'claude-opus-5-5', 1, '4', '20', 64000))
    if with_fable:
        out.append(_model(FABLE, 'claude-fable-5-2', 1, '8', '40', 64000))
    return tuple(out)


class _Provider:
    """Answers {'ok': True}; `fail` names the endpoints that answer HTTP 400 instead. Records every call."""
    calls: list = []
    sent: list = []        # the keyword names of every call: a routing instruction must never reach a provider
    fail: set = set()
    efforts: list = []

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.last_usage = None
        self.last_response_model = endpoint.model
        self.last_finish_reason = 'end_turn'

    def complete_json(self, **kw):
        _Provider.calls.append((self.endpoint.name, kw.get('max_tokens')))
        _Provider.efforts.append((self.endpoint.name, self.endpoint.effort))
        _Provider.sent.append(sorted(kw))
        if self.endpoint.name in _Provider.fail:
            raise ModelHTTPError('model request failed: HTTP 400: nope', status=400)
        return {'ok': True}


def _gw(catalog=None, **kw):
    _Provider.calls, _Provider.sent, _Provider.fail, _Provider.efforts = [], [], set(), []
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
            self.assertIsNone(S.plan_for(OWNER, {}))
            gw = _gw()
            self.assertIsNone(S.bind(gw, OWNER, {}))
            self.assertIsNone(gw.stage_plan)

    def test_an_unknown_flag_value_fails_loudly_and_there_is_no_all(self):
        from omni_prod import stage_routing as S
        for bad in ('all', 'yes', '1', 'true', 'Owner2'):
            with mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': bad}):
                with self.assertRaises(ValueError, msg=bad):
                    S.plan_for(OWNER, {})

    def test_only_the_owner_account_gets_the_plan_and_the_founder_list_does_not_widen_it(self):
        from omni_prod import stage_routing as S
        with _on(), mock.patch.dict(os.environ, {'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER},usr_partner'}):
            self.assertIsNotNone(S.plan_for(OWNER, {}))
            self.assertIsNone(S.plan_for('usr_partner', {}))
            self.assertIsNone(S.plan_for(None, {}))
            self.assertIsNone(S.plan_for('', {}))

    def test_the_real_worker_binding_carries_the_plan_into_the_evidence_for_the_owner_only(self):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation
        with _on():
            out = bind_model_budget_to_reservation(_gw(), _request(OWNER))
            self.assertEqual(out['stage_routing']['binding'], 'stage_routing')
            self.assertTrue(out['stage_routing']['independence_waived'])
            self.assertEqual(out['stage_routing']['stages']['architecture']['models'], [FABLE, OPUS])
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
            S.bind(gw, OWNER, {})
        self.assertIn(FABLE, str(ctx.exception))
        self.assertIsNone(gw.stage_plan)

    def test_a_model_named_only_for_images_is_required_at_bind_time(self):
        from omni_prod.stage_routing import Stage, StagePlan
        gw = _gw(tuple(row for row in _catalog() if row.endpoint.name != GEMINI_FLASH))
        plan = StagePlan({'review': Stage(first=(OPUS,), max_tokens_floor=8000, image_models=('gemini-3-8-flash',))})
        with self.assertRaisesRegex(ModelGatewayError, 'gemini-3-8-flash'):
            gw.bind_stage_routing(plan)
        self.assertIsNone(gw.stage_plan)


class TheRouting(unittest.TestCase):
    def setUp(self):
        from omni_prod import stage_routing as S
        self.gw = _gw()
        with _on():
            S.bind(self.gw, OWNER, {})

    def call(self, task, **kw):
        return self.gw.complete_json(system='s', user='u', max_tokens=kw.pop('max_tokens', 2000), task=task, **kw)

    def names(self):
        return [n for n, _ in _Provider.calls]

    def test_each_stage_goes_to_its_model_and_only_to_it(self):
        for task in ('architecture', 'codegen', 'review'):
            self.call(task)
        self.assertEqual(self.names(), [FABLE, OPUS_5_6, OPUS])

    def test_the_owners_codegen_and_first_repair_carry_their_effort_and_the_other_stages_none(self):
        # bld_21b7922e (2026-12-13): codegen ended with 128000 output tokens and no text on Opus 5.5 and on Fable 5.2
        for task in ('architecture', 'codegen', 'review', 'repair'):
            self.call(task)
        self.assertEqual(_Provider.efforts, [(FABLE, None), (OPUS_5_6, 'medium'), (OPUS, None), (SONNET_5_6, 'low')])
        _Provider.efforts = []
        _Provider.fail = {OPUS_5_6, OPUS}
        self.call('codegen')                      # the planned fallbacks of the stage keep low, never the new model's level
        self.assertEqual(_Provider.efforts, [(OPUS_5_6, 'medium'), (OPUS, 'low'), (FABLE, 'low')])

    def test_the_evidence_names_the_stage_effort_and_a_normal_build_sends_none(self):
        from omni_prod.stage_routing import MEASUREMENT_PLAN, StagePlan
        stages = StagePlan(dict(MEASUREMENT_PLAN)).evidence()['stages']
        self.assertEqual({t: v.get('effort') for t, v in stages.items()},
                         {'architecture': None, 'codegen': 'low', 'review': None, 'repair': None})
        self.assertEqual({t: v.get('model_effort') for t, v in stages.items()},
                         {'architecture': None, 'codegen': {OPUS_5_6: 'medium'}, 'review': None, 'repair': {SONNET_5_6: 'low'}})
        gw = _gw()                                # no plan bound: the customer path
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertTrue(_Provider.efforts and all(e is None for _, e in _Provider.efforts))

    def test_an_unknown_effort_or_a_model_that_takes_none_raises_before_the_first_call(self):
        from omni_prod.stage_routing import Stage, StagePlan
        with self.assertRaises(ValueError):
            Stage(first=(OPUS,), max_tokens_floor=1000, effort='extreme')
        gw = _gw()
        plan = StagePlan({'codegen': Stage(first=(SONNET,), max_tokens_floor=1000, effort='low')})
        with self.assertRaises(ValueError):       # Sonnet 5.5 is held on between_tools: no effort is sent to it
            gw.bind_stage_routing(plan)
        self.assertIsNone(gw.stage_plan)
        self.assertEqual(_Provider.calls, [])

    def test_the_output_floor_lifts_a_small_request_but_not_past_the_models_maximum(self):
        self.gw.bind_budget(Decimal('2'))
        self.call('architecture', max_tokens=6000)
        self.call('codegen', max_tokens=16384)
        self.assertEqual(_Provider.calls, [(FABLE, 16000), (OPUS_5_6, 32000)])
        gw = _gw((_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', 64000), _model(OPUS, 'claude-opus-5-5', 1, '4', '20', 16384),
                  _model(OPUS_5_6, 'claude-opus-5-6', 1, '4', '20', 16384), _model(SONNET_5_6, 'claude-sonnet-5-6', 1, '2', '10', 64000),
                  _model(FABLE, 'claude-fable-5-2', 1, '8', '40', 64000),
                  _model(GEMINI_FLASH, 'gemini-3.8-flash', 1, '0.75', '3.75', 32768)))
        from omni_prod import stage_routing as S
        with _on():
            S.bind(gw, OWNER, {})
        gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual(_Provider.calls, [(OPUS_5_6, 16384)])

    def test_owner_architecture_keeps_the_stage_floor_when_the_maximum_would_exceed_half_the_budget(self):
        self.gw.bind_budget(Decimal('2'))
        self.call('architecture')
        self.assertEqual(_Provider.calls, [(FABLE, 16000)])

    def test_exact_cap_keeps_the_stage_callers_own_cap_instead_of_the_stage_floor_and_the_model_maximum(self):
        """S3 (#733 body): the router widened the website crew's explicit caps (architecture 16,000 to the model maximum 64,000;
        review 3,000 to the floor 8,000; codegen 6,000 to 64,000). With exact_cap the call keeps the cap it asked for, through
        the real crew path (site_content.agents._complete); without it nothing changes."""
        from omni_prod.attempt_ledger import TaskTaggedGateway
        from omni_prod.site_content.agents import _complete
        for task, cap in (('architecture', 16000), ('codegen', 6000), ('review', 3000)):
            _Provider.calls, _Provider.sent = [], []
            out = _complete(TaskTaggedGateway(self.gw, task), system='s', user='u', max_tokens=cap, guard=lambda d: None,
                            exact_cap=True)
            self.assertEqual(out, {'ok': True})
            self.assertEqual([c for _, c in _Provider.calls], [cap], task)
            self.assertNotIn('exact_cap', _Provider.sent[0])
        _Provider.calls = []
        self.call('review', max_tokens=3000)                       # not exact: the floor still lifts it, as ever
        self.assertEqual(_Provider.calls, [(OPUS, 8000)])

    def test_exact_cap_is_still_clamped_to_the_models_own_maximum_and_a_bad_value_raises_loudly(self):
        gw = _gw((_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', 64000), _model(OPUS, 'claude-opus-5-5', 1, '4', '20', 4096),
                  _model(OPUS_5_6, 'claude-opus-5-6', 1, '4', '20', 4096), _model(SONNET_5_6, 'claude-sonnet-5-6', 1, '2', '10', 64000),
                  _model(FABLE, 'claude-fable-5-2', 1, '8', '40', 64000),
                  _model(GEMINI_FLASH, 'gemini-3.8-flash', 1, '0.75', '3.75', 32768)))
        from omni_prod import stage_routing as S
        with _on():
            S.bind(gw, OWNER, {})
        gw.complete_json(system='s', user='u', max_tokens=9000, task='codegen', exact_cap=True)
        self.assertEqual(_Provider.calls, [(OPUS_5_6, 4096)])
        for bad in ('yes', 1, None):
            with self.assertRaisesRegex(ValueError, 'exact_cap must be true or false'):
                gw._route('complete_json', {'system': 's', 'user': 'u', 'max_tokens': 2000, 'exact_cap': bad}, 'codegen')
        with self.assertRaisesRegex(ValueError, 'explicit positive max_tokens'):
            gw.complete_json(system='s', user='u', max_tokens=0, task='codegen', exact_cap=True)

    def test_exact_cap_is_kept_without_a_stage_plan_too(self):
        gw = _gw()
        gw.complete_json(system='s', user='u', max_tokens=2000, task='general', exact_cap=True)
        self.assertEqual(_Provider.calls[-1][1], 2000)
        self.assertNotIn('exact_cap', _Provider.sent[-1])
        gw.complete_json(system='s', user='u', max_tokens=2000, task='general')       # not exact: the owner's 2026-11-29 maximum
        self.assertEqual(_Provider.calls[-1][1], 64000)

    def test_owner_codegen_uses_maximum_output_only_when_it_fits_the_existing_budget_rule(self):
        self.call('codegen')
        self.assertEqual(_Provider.calls, [(OPUS_5_6, 64000)])
        self.gw.bind_budget(Decimal('2'))
        _Provider.calls = []
        self.call('codegen')
        self.assertEqual(_Provider.calls, [(OPUS_5_6, 32000)])

    def test_owner_codegen_uses_fable_when_opus_fails_and_reports_all_routes_failed(self):
        _Provider.fail = {OPUS_5_6, OPUS}
        self.call('codegen')
        self.assertEqual(self.names(), [OPUS_5_6, OPUS, FABLE])
        _Provider.calls = []
        _Provider.fail = {OPUS_5_6, OPUS, FABLE}
        with self.assertRaises(ModelGatewayError):
            self.call('codegen')
        self.assertEqual(self.names(), [OPUS_5_6, OPUS, FABLE])

    def test_owner_architecture_uses_planned_fallback_when_fable_fails(self):
        _Provider.fail = {FABLE}
        self.call('architecture')
        self.assertEqual(self.names(), [FABLE, OPUS])
        self.assertIn('planned escalation', self.gw.recorder.records[-1].selection_reason)

    def test_owner_architecture_reports_failure_when_all_planned_models_fail(self):
        _Provider.fail = {FABLE, OPUS}
        with self.assertRaises(ModelGatewayError):
            self.call('architecture')
        self.assertEqual(self.names(), [FABLE, OPUS])

    def test_repair_is_sonnet_first_then_opus_from_the_second_call_on(self):
        for _ in range(3):
            self.call('repair')
        self.assertEqual(self.names(), [SONNET_5_6, OPUS, OPUS])

    def test_repair_escalates_inside_a_call_when_the_first_model_fails_and_the_count_is_per_call_not_per_retry(self):
        _Provider.fail = {SONNET_5_6, SONNET}
        self.call('repair')                 # call 1: both Sonnets fail, the plan's escalation (Opus) answers
        self.call('repair')                 # call 2: Opus first (and Sonnet is still down: not tried first)
        self.assertEqual(self.names(), [SONNET_5_6, SONNET, OPUS, OPUS])
        self.assertEqual(self.gw.stage_calls['repair'], 2)

    def test_a_staged_task_whose_planned_models_all_fail_raises_and_never_falls_to_another_model(self):
        _Provider.fail = {OPUS_5_6, OPUS, FABLE}
        with self.assertRaises(ModelGatewayError):
            self.call('codegen')
        self.assertEqual(self.names(), [OPUS_5_6, OPUS, FABLE])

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
            S.bind(gw, OWNER, {})
        _Provider.fail = {OPUS_5_6, OPUS, FABLE}
        with self.assertRaises(ModelGatewayError):
            gw.complete_json(system='s', user='u', max_tokens=2000, task='codegen')
        self.assertEqual([n for n, _ in _Provider.calls], [OPUS_5_6, OPUS, FABLE])

    def test_the_attempt_says_it_was_the_plan_that_chose(self):
        self.call('architecture')
        reasons = [e.reason for e in self.gw.events] + [str(getattr(e, 'error', '')) for e in self.gw.events]
        decisions = [r for r in self.gw.recorder.records] if hasattr(self.gw.recorder, 'records') else []
        text = ' '.join(map(str, decisions)) + ' '.join(reasons)
        self.assertIn('stage routing (owner measurement) for architecture, call #1: planned model', text)

    def test_the_attempt_record_names_the_effort_that_was_sent_so_the_next_build_can_show_its_effect(self):
        # bld_21b7922e: the hypothesis (thinking used the cap) is proved or refuted by what each attempt sent and spent
        self.call('codegen')
        self.call('architecture')
        reasons = [r.selection_reason for r in self.gw.recorder.records]
        self.assertEqual(len(reasons), 2)
        self.assertIn('; effort=medium', reasons[0])
        self.assertNotIn('effort', reasons[1])

    def test_images_still_go_only_to_a_model_with_vision_evidence_so_opus_review_of_a_screenshot_is_refused(self):
        from omni_prod.stage_routing import Stage, StagePlan
        self.gw.bind_stage_routing(StagePlan({'review': Stage(first=(OPUS,), max_tokens_floor=8000)}))
        # Opus 5.5 is not in vision_models.VISION_MODELS (no probe run of it exists yet): the design review's screenshots
        # are refused loudly instead of being sent to a model nobody has shown reads them.
        with self.assertRaises(ModelGatewayError) as ctx:
            self.call('review', images=(b'\x89PNG\r\n\x1a\n' + b'0' * 8,))
        self.assertIn('no vision-capable model route', str(ctx.exception))
        self.assertEqual(_Provider.calls, [])


class TheVisualReview(unittest.TestCase):
    """Use the installed critic, shipped catalog and reservation binding through the provider HTTP boundary."""

    @classmethod
    def setUpClass(cls):
        from PIL import Image
        from omni_prod.model_catalog import parse_model_catalog

        catalog = Path(__file__).resolve().parents[1] / 'infra/worker-host/model-catalog.json'
        cls.catalog = parse_model_catalog(catalog.read_text(encoding='utf-8'), {
            'ANTHROPIC_API_KEY': 'test-anthropic', 'GEMINI_API_KEY': 'test-gemini',
        })
        cls.sheets = []
        for page, viewport, colour in (('/', 'desktop', 'red'), ('/menu.html', 'desktop', 'blue'),
                                       ('/', 'mobile', 'green'), ('/menu.html', 'mobile', 'purple')):
            with io.BytesIO() as image:
                Image.new('RGB', (16, 16), colour).save(image, format='JPEG')
                cls.sheets.append({'page': page, 'viewport': viewport, 'image': image.getvalue()})

    def setUp(self):
        self.calls = []
        self.reject_sonnet = False
        self.enterContext(mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': 'owner', 'OMNI_MODEL_ONLY': '',
                                                      'OMNI_DESIGN_REVIEW': 'founder',
                                                      'OMNI_FOUNDER_NO_BUILD_LIMIT': '1',
                                                      'OMNI_FOUNDER_ACCOUNT_IDS': f'{OWNER},usr_partner'}))
        self.enterContext(mock.patch('omni_prod.model_gateway.request.urlopen', side_effect=self.provider_response))

    def provider_response(self, req, timeout):
        body = json.loads(req.data)
        self.calls.append((req.full_url, body))
        if self.reject_sonnet == 'both' or (self.reject_sonnet is True and body['model'] == 'claude-sonnet-5-5'):
            raise HTTPError(req.full_url, 400, 'image review rejected', {}, io.BytesIO(b'image review rejected'))
        verdict = json.dumps({'score': 82, 'summary': 'Clear navigation', 'findings': []})
        usage = {'input_tokens': 6500, 'output_tokens': 100}
        if req.full_url.endswith('/messages'):
            if self.reject_sonnet == 'invalid_json' and body['model'] == 'claude-sonnet-5-5':
                response = {'content': [{'type': 'text', 'text': 'The customer request needs review first. ' + verdict}],
                            'stop_reason': 'end_turn'}
            else:
                response = {'content': [{'type': 'text', 'text': verdict}], 'stop_reason': 'end_turn'}
        else:
            response = {'choices': [{'message': {'content': verdict}, 'finish_reason': 'stop'}]}
        if body.get('stream') is True:      # review of #645 (S3): the catalog's Opus and Fable entries stream
            return io.BytesIO(_stream([verdict], out_tokens=usage['output_tokens']))
        return io.BytesIO(json.dumps({'model': body['model'], 'usage': usage, **response}).encode())

    def gateway(self, *, account=OWNER, budget='5', catalog=None, policy=None):
        from omni_prod.worker_tasks import bind_model_budget_to_reservation
        policy = policy or ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                         external_budget_usd=Decimal('50'), max_external_calls_per_build=100)
        gateway = RoutedModelGateway(ranked=self.catalog if catalog is None else catalog, policy=policy,
                                     transient_retries=0)
        request = _request(account)
        request['economics_quote']['components']['llm_maximum_usd'] = budget
        return gateway, bind_model_budget_to_reservation(gateway, request)

    def review(self, gateway, *, account=OWNER):
        visual_qa = VisualQAExecutor(None)
        repairer = RepairAgent(TaskTaggedGateway(gateway, 'repair'))
        engine = AutonomousProductEngine(architect=None, generator=None, repairer=repairer, executor=visual_qa)
        self.assertTrue(install_design_critic(engine, {'user_id': account}, 'Make the menu easy to find'))
        return visual_qa.design_critic.review(
            spec=None, shots={'desktop': self.sheets[0]['image']}, full=self.sheets)

    def test_full_page_owner_review_reaches_sonnet_and_records_the_pages_and_cost(self):
        gateway, binding = self.gateway()
        result = self.review(gateway)
        self.assertEqual(result['status'], 'REVIEWED', result)
        [attempt] = gateway.recorder.records
        self.assertEqual(attempt.task_type, 'review')
        self.assertEqual((result['model'], result['score']), ('claude-sonnet-5-5', 82))
        self.assertEqual(result['saw'], {'pictures': 'whole pages', 'pages': ['/', '/menu.html'],
                                         'images': 4, 'not_shown': []})

        [(url, body)] = self.calls
        self.assertEqual(url, 'https://api.anthropic.com/v1/messages')
        self.assertEqual((body['model'], body['max_tokens']), ('claude-sonnet-5-5', 8000))
        self.assertIn('pictures of every page of the site', body['system'])
        *images, instruction = body['messages'][0]['content']
        self.assertEqual([(block['type'], block['source']['media_type']) for block in images],
                         [('image', 'image/jpeg')] * 4)
        self.assertEqual([base64.b64decode(block['source']['data']) for block in images],
                         [self.sheets[i]['image'] for i in (0, 2, 1, 3)])
        self.assertEqual(json.loads(instruction['text'])['screenshots'],
                         [{'page': page, 'viewport': viewport}
                          for page in ('/', '/menu.html') for viewport in ('desktop', 'mobile')])

        review_plan = binding['stage_routing']['stages']['review']
        self.assertEqual((review_plan['models'], review_plan['image_models']), ([OPUS], [SONNET, GEMINI_FLASH]))
        self.assertEqual((attempt.provider, attempt.outcome), (SONNET, 'ok'))
        self.assertEqual([candidate['name'] for candidate in attempt.candidate_set], [SONNET, GEMINI_FLASH])
        self.assertIn('vision call (4 image(s))', attempt.selection_reason)
        self.assertGreater(attempt.authorized_cost_usd, Decimal('0.104'))  # four image allowances and 8,000 output
        self.assertEqual(attempt.metered_cost_usd, Decimal('0.014'))
        self.assertEqual((gateway.state.external_calls, gateway.state.external_spend_usd), (1, Decimal('0.014')))

    def test_owner_text_review_still_reaches_opus(self):
        gateway, _ = self.gateway()
        gateway.complete_json(system='Review this code', user='Review input', task='review', images=())
        [(_, body)] = self.calls
        self.assertEqual((body['model'], body['messages'][0]['content']), ('claude-opus-5-5', 'Review input'))
        self.assertEqual(gateway.recorder.records[0].task_type, 'review')

    def test_non_owner_visual_review_uses_the_normal_catalog_ranking(self):
        gateway, binding = self.gateway(account='usr_partner')
        self.assertNotIn('stage_routing', binding)
        result = self.review(gateway, account='usr_partner')
        self.assertEqual((result['status'], result['model']), ('REVIEWED', 'gemini-3.8-flash'))
        self.assertEqual([body['model'] for _, body in self.calls], ['gemini-3.8-flash'])

    def test_an_unverified_model_behind_the_image_route_is_refused_before_contact(self):
        catalog = tuple(replace(row, endpoint=replace(row.endpoint, model='claude-opus-5-5'))
                        if row.endpoint and row.endpoint.name in (SONNET, GEMINI_FLASH) else row for row in self.catalog)
        gateway, _ = self.gateway(catalog=catalog)
        self.assert_review_not_run(self.review(gateway), 'no vision-capable model route')
        self.assertEqual({(event.provider, event.model, event.ok) for event in gateway.events},
                         {(SONNET, 'claude-opus-5-5', False), (GEMINI_FLASH, 'claude-opus-5-5', False)})
        self.assertTrue(all('not contacted: no evidence' in event.error for event in gateway.events))
        self.assert_no_provider_contact(gateway)

    def test_a_small_reservation_refuses_the_visual_review_before_contact(self):
        gateway, _ = self.gateway(budget='0.01')
        self.assert_review_not_run(self.review(gateway), 'external model budget exceeded')
        self.assert_no_provider_contact(gateway)

    def test_external_calls_disabled_by_policy_refuse_the_visual_review_before_contact(self):
        gateway, _ = self.gateway(policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=False))
        self.assert_review_not_run(self.review(gateway), 'external model call blocked by policy')
        self.assert_no_provider_contact(gateway)

    def test_invalid_json_from_sonnet_escalates_to_the_planned_vision_fallback(self):
        gateway, _ = self.gateway()
        self.reject_sonnet = 'invalid_json'
        result = self.review(gateway)
        self.assertEqual((result['status'], result['model']), ('REVIEWED', 'gemini-3.8-flash'))
        self.assertEqual([body['model'] for _, body in self.calls], ['claude-sonnet-5-5', 'gemini-3.8-flash'])
        self.assertEqual([record.outcome for record in gateway.recorder.records], ['error', 'ok'])

    def test_a_provider_error_uses_the_planned_vision_fallback_not_normal_ranking(self):
        gateway, _ = self.gateway()
        self.reject_sonnet = True
        result = self.review(gateway)
        self.assertEqual((result['status'], result['model']), ('REVIEWED', 'gemini-3.8-flash'))
        self.assertEqual([body['model'] for _, body in self.calls], ['claude-sonnet-5-5', 'gemini-3.8-flash'])
        self.assertEqual([record.outcome for record in gateway.recorder.records], ['error', 'ok'])

    def test_when_sonnet_and_gemini_both_fail_the_review_is_not_run_and_no_third_model_is_contacted(self):
        gateway, _ = self.gateway()
        self.reject_sonnet = 'both'
        self.assert_review_not_run(self.review(gateway), 'model routes failed')
        self.assertEqual([body['model'] for _, body in self.calls], ['claude-sonnet-5-5', 'gemini-3.8-flash'])
        self.assertEqual([record.outcome for record in gateway.recorder.records], ['error', 'error'])
        self.assertEqual(gateway.state.external_spend_usd, Decimal('0'))

    def test_when_sonnet_answers_gemini_is_never_contacted(self):
        gateway, _ = self.gateway()
        self.assertEqual(self.review(gateway)['status'], 'REVIEWED')
        self.assertEqual([body['model'] for _, body in self.calls], ['claude-sonnet-5-5'])

    def assert_review_not_run(self, result, reason):
        self.assertEqual(result['status'], 'NOT_RUN', result)
        self.assertIn(reason, result['reason'])
        for key in ('model', 'saw', 'score'):
            self.assertNotIn(key, result)

    def assert_no_provider_contact(self, gateway):
        self.assertEqual(self.calls, [])
        self.assertEqual(gateway.recorder.records, [])
        self.assertEqual((gateway.state.external_calls, gateway.state.external_spend_usd), (0, Decimal('0')))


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


class ExactCapMoney(unittest.TestCase):
    """An exact-cap call is authorized at the cost of the cap it keeps, and the build budget still refuses it when that worst
    case does not fit -- on the owner's stage plan and without it. Only the provider is a double."""

    def check(self, staged):
        import dataclasses
        from omni_prod.model_policy import ModelPolicyViolation
        from omni_prod.model_router import estimated_cost
        from omni_prod import stage_routing as S
        gw = _gw()
        if staged:
            with _on():
                S.bind(gw, OWNER, {})
        gw.complete_json(system='s', user='u', max_tokens=3000, task='review', exact_cap=True)
        rec = [r for r in gw.recorder.records if r.kind == 'provider_call'][-1]
        model = {m.endpoint.name: m for m in gw.ranked}.get(rec.provider) or gw.stage_models[rec.provider]
        want = estimated_cost(model.option, input_tokens=len('su'.encode()) + 64, output_tokens=3000)
        self.assertEqual(Decimal(str(rec.authorized_cost_usd)), want)
        gw2 = _gw()          # a budget that cannot cover the worst case of the stated cap: never a free pass
        if staged:
            with _on():
                S.bind(gw2, OWNER, {})
        gw2.policy = dataclasses.replace(gw2.policy, external_budget_usd=Decimal('0.000001'))
        with self.assertRaises(ModelPolicyViolation):
            gw2.complete_json(system='s', user='u', max_tokens=3000, task='review', exact_cap=True)

    def test_staged_authorization_is_at_the_stated_cap_and_the_budget_still_refuses(self):
        self.check(True)

    def test_unstaged_authorization_is_at_the_stated_cap_and_the_budget_still_refuses(self):
        self.check(False)

    def test_a_bad_exact_cap_raises_through_the_public_api_too(self):
        gw = _gw()
        for bad in (None, 0, '', 'yes', 1):
            for call in (gw.complete_json, gw.complete):
                with self.assertRaisesRegex(ValueError, 'exact_cap must be true or false', msg=repr(bad)):
                    call(system='s', user='u', max_tokens=2000, task='general', exact_cap=bad)


if __name__ == '__main__':
    unittest.main()


class TheRealCatalogAndTheNightlyBuild(unittest.TestCase):
    """Review of #640: the plan's output floors met the real catalog's maximums, and the nightly self-test took the plan."""

    def _real_catalog(self):
        from omni_prod.model_catalog import parse_model_catalog
        raw = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
        env = {m['api_key_env']: 'k' for m in json.loads(raw)}
        return {m.option.model: m.max_output_tokens for m in parse_model_catalog(raw, env)}

    def test_the_real_catalog_lets_every_staged_model_reach_its_stage_floor(self):
        from omni_prod.stage_routing import MEASUREMENT_PLAN
        maxima = self._real_catalog()
        for task, stage in MEASUREMENT_PLAN.items():
            for model in stage.all_models():
                real = {OPUS: 'claude-opus-5-5', FABLE: 'claude-fable-5-2', SONNET: 'claude-sonnet-5-5',
                        GEMINI_FLASH: 'gemini-3.8-flash', OPUS_5_6: 'claude-opus-5-6', SONNET_5_6: 'claude-sonnet-5-6'}[model]
                self.assertGreaterEqual(maxima[real], stage.max_tokens_floor, f'{task}/{model}')

    def test_staged_codegen_with_the_real_maximums_gets_at_least_32000_when_the_caller_asks_for_64000(self):
        from omni_prod import stage_routing as S
        maxima = self._real_catalog()
        gw = _gw((_model(SONNET, 'claude-sonnet-5-5', 92, '2', '10', maxima['claude-sonnet-5-5']),
                  _model(OPUS, 'claude-opus-5-5', 1, '4', '20', maxima['claude-opus-5-5']),
                  _model(OPUS_5_6, 'claude-opus-5-6', 1, '4', '20', maxima['claude-opus-5-6']),
                  _model(SONNET_5_6, 'claude-sonnet-5-6', 1, '2', '10', maxima['claude-sonnet-5-6']),
                  _model(FABLE, 'claude-fable-5-2', 1, '8', '40', maxima['claude-fable-5-2']),
                  _model(GEMINI_FLASH, 'gemini-3.8-flash', 1, '0.75', '3.75', maxima['gemini-3.8-flash'])))
        with _on():
            S.bind(gw, OWNER, {})
        gw.complete_json(system='s', user='u', max_tokens=64000, task='codegen')
        (name, tokens), = _Provider.calls
        self.assertEqual(name, OPUS_5_6)
        self.assertGreaterEqual(tokens, 32000)

    def test_the_nightly_self_test_build_takes_no_stage_plan_even_on_the_owner_account(self):
        """Review of #645, B1. The real path: the admission (investor_app._m5_build_economics_quote) inside the self-test's
        container writes `nightly_selftest: True` into the quote; the WORKER, whose environment never has
        OMNI_NIGHTLY_SELFTEST, binds the build with the real bind_model_budget_to_reservation. The env var is removed for
        the worker step, so only the quote can keep the plan off. The owner's ordinary build, admitted the same way without
        the marker, does take the plan on the same worker: the quote is what decides."""
        from tests.test_nightly_selftest_review import S2WorkerFollowsTheQuote as Admission
        from omni_prod.worker_tasks import bind_model_budget_to_reservation
        nightly, ordinary = Admission.admitted(True), Admission.admitted(False)
        self.assertIs(nightly['economics_quote']['components']['nightly_selftest'], True)
        worker_env = {k: v for k, v in os.environ.items() if not k.startswith('OMNI_NIGHTLY')}
        worker_env['OMNI_STAGE_ROUTING'] = 'owner'
        with mock.patch.dict(os.environ, worker_env, clear=True):
            self.assertNotIn('OMNI_NIGHTLY_SELFTEST', os.environ)
            gw = _gw()
            out = bind_model_budget_to_reservation(gw, nightly)
            self.assertNotIn('stage_routing', out)
            self.assertIsNone(gw.stage_plan)
            gw2 = _gw()
            out2 = bind_model_budget_to_reservation(gw2, ordinary)
            self.assertEqual(out2['stage_routing']['binding'], 'stage_routing')
            self.assertIsNotNone(gw2.stage_plan)

    def test_a_missing_quote_or_a_bad_marker_raises_and_is_never_read_as_an_ordinary_build(self):
        from omni_prod import stage_routing as S
        with _on():
            with self.assertRaises(TypeError):
                S.plan_for(OWNER, None)
            for bad in ('true', 1, 'yes', None):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    S.plan_for(OWNER, {'nightly_selftest': bad})
            self.assertIsNone(S.plan_for(OWNER, {'nightly_selftest': True}))
            self.assertIsNotNone(S.plan_for(OWNER, {'nightly_selftest': False}))


def _sse(events) -> bytes:
    return ''.join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _stream(text_parts, stop='end_turn', *, out_tokens=900, stop_event=True, extra=(), model='claude-opus-5-5'):
    events = [{'type': 'message_start', 'message': {'id': 'msg_1', 'model': model, 'content': [],
                                                    'usage': {'input_tokens': 1200, 'output_tokens': 1,
                                                              'cache_read_input_tokens': 0}}},
              {'type': 'ping'},
              {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'thinking', 'thinking': ''}},
              {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'thinking_delta', 'thinking': 'hmm'}},
              {'type': 'content_block_stop', 'index': 0},
              {'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'text', 'text': ''}},
              *({'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'text_delta', 'text': t}} for t in text_parts),
              {'type': 'content_block_stop', 'index': 1}, *extra,
              {'type': 'message_delta', 'delta': {'stop_reason': stop}, 'usage': {'output_tokens': out_tokens}}]
    if stop_event:
        events.append({'type': 'message_stop'})
    return _sse(events)


class _StreamWire:
    def __init__(self, *answers):
        self.answers, self.bodies, self.timeouts = list(answers), [], []

    def urlopen(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode()))
        self.timeouts.append(timeout)
        answer = self.answers.pop(0)
        resp = io.BytesIO(answer)
        resp.headers = {}
        resp.__enter__ = lambda *a: resp
        return _Ctx(resp)


class _Ctx:
    def __init__(self, resp):
        self.resp = resp

    def __enter__(self):
        return self.resp

    def __exit__(self, *a):
        return False


class TheOwnerEmptyArchitectureResponse(unittest.TestCase):
    def _architecture_gateway(self, *answers):
        from omni_prod import stage_routing as S
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import OpenAICompatibleGateway

        wire = _StreamWire(*answers)
        raw = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
        catalog = parse_model_catalog(raw, {m['api_key_env']: 'k' for m in json.loads(raw)})
        gw = RoutedModelGateway(
            ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                  external_budget_usd=Decimal('25'), max_external_calls_per_build=400),
            gateway_factory=lambda endpoint: OpenAICompatibleGateway(endpoint, urlopen=wire.urlopen),
            primary=None, fallback=(), transient_retries=0)
        with _on():
            S.bind(gw, OWNER, {})
        return gw, wire

    def test_empty_max_tokens_response_is_metered_and_opus_serves_the_architecture(self):
        # Fable spends its whole allowance thinking twice (the first request and the one low-effort retry), so the
        # failure stays loud and the next route serves. The retry is its own metered attempt.
        gw, wire = self._architecture_gateway(
            _stream([], stop='max_tokens', model='claude-fable-5-2'),
            _stream([], stop='max_tokens', model='claude-fable-5-2'),
            _stream(['{"ok": true}']),
        )
        self.assertEqual(gw.complete_json(system='s', user='u', task='architecture'), {'ok': True})
        self.assertEqual([body['model'] for body in wire.bodies], ['claude-fable-5-2', 'claude-fable-5-2', 'claude-opus-5-5'])
        self.assertEqual([body['max_tokens'] for body in wire.bodies], [128000, 128000, 128000])
        self.assertNotIn('output_config', wire.bodies[0])                 # the architecture stage sends no effort
        self.assertEqual(wire.bodies[1]['output_config']['effort'], 'low')
        self.assertTrue(all(body['stream'] for body in wire.bodies))
        first, retry, second = gw.recorder.records
        self.assertIn('empty model response (stop_reason=max_tokens)', first.failure_reason)
        self.assertGreater(first.metered_cost_usd, 0)
        self.assertGreater(retry.metered_cost_usd, 0)
        self.assertEqual(second.outcome, 'ok')
        self.assertEqual(gw.state.external_calls, 3)

    def test_an_answer_that_was_all_thinking_is_retried_at_low_effort_on_the_same_route(self):
        # bld_21b7922e (2026-12-13): the architecture call died with no text on both routes. The same route, asked to
        # think less, answers: nothing is thrown away and no second model is paid.
        gw, wire = self._architecture_gateway(
            _stream([], stop='max_tokens', model='claude-fable-5-2'),
            _stream(['{"ok": true}'], model='claude-fable-5-2'),
        )
        self.assertEqual(gw.complete_json(system='s', user='u', task='architecture'), {'ok': True})
        self.assertEqual([body['model'] for body in wire.bodies], ['claude-fable-5-2', 'claude-fable-5-2'])
        self.assertNotIn('output_config', wire.bodies[0])
        self.assertEqual(wire.bodies[1]['output_config']['effort'], 'low')
        # no text to continue from: the retry is the same request, not an assistant turn plus "continue"
        self.assertEqual(wire.bodies[0]['messages'], wire.bodies[1]['messages'])
        self.assertEqual(len(gw.recorder.records), 2)
        self.assertTrue(all(r.metered_cost_usd > 0 for r in gw.recorder.records))
        self.assertEqual(gw.state.external_calls, 2)

    def test_empty_max_tokens_codegen_response_is_metered_then_fable_writes_the_code(self):
        from omni_prod import stage_routing as S
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import OpenAICompatibleGateway

        wire = _StreamWire(
            _stream([], stop='max_tokens', model='claude-opus-5-6'),       # at medium
            _stream([], stop='max_tokens', model='claude-opus-5-6'),       # its one retry, at low
            _stream([], stop='max_tokens', model='claude-opus-5-5'),
            _stream(['{"ok": true}'], model='claude-fable-5-2'),
        )
        raw = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
        catalog = parse_model_catalog(raw, {m['api_key_env']: 'k' for m in json.loads(raw)})
        gw = RoutedModelGateway(
            ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                                  external_budget_usd=Decimal('25'), max_external_calls_per_build=400),
            gateway_factory=lambda endpoint: OpenAICompatibleGateway(endpoint, urlopen=wire.urlopen),
            primary=None, fallback=(), transient_retries=0)
        with _on():
            S.bind(gw, OWNER, {})

        self.assertEqual(gw.complete_json(system='s', user='u', task='codegen'), {'ok': True})
        self.assertEqual([(body['model'], body['output_config']['effort']) for body in wire.bodies],
                         [('claude-opus-5-6', 'medium'), ('claude-opus-5-6', 'low'), ('claude-opus-5-5', 'low'),
                          ('claude-fable-5-2', 'low')])
        self.assertEqual([body['max_tokens'] for body in wire.bodies], [128000] * 4)
        *failed, last = gw.recorder.records
        self.assertEqual(len(failed), 3)
        for record in failed:
            self.assertGreater(record.metered_cost_usd, 0)
        self.assertIn('empty model response (stop_reason=max_tokens)', failed[0].failure_reason)
        self.assertIn('empty model response (stop_reason=max_tokens)', failed[2].failure_reason)
        self.assertEqual(last.outcome, 'ok')
        self.assertEqual(gw.state.external_calls, 4)


class TheLongAnswerStreams(unittest.TestCase):
    """Review of #645, S3. A non-streaming request is bounded as a whole by the socket timeout (300 s in the catalog), and
    the stage plan asks Opus for 32000 tokens and Fable for 16000: by Anthropic's own non-streaming estimate (128000 output
    tokens per hour) that is 900 s and 450 s. The real catalog's Opus and Fable entries stream; the real
    OpenAICompatibleGateway sends `stream: true` and assembles the answer and its usage from the events. Only the HTTP
    transport is a double."""

    def endpoint(self, model):
        from omni_prod.model_catalog import parse_model_catalog
        raw = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
        env = {m['api_key_env']: 'k' for m in json.loads(raw)}
        entry = next(m for m in parse_model_catalog(raw, env) if m.option.model == model)
        return entry.endpoint or entry.stage_endpoint

    def test_every_staged_model_whose_floor_outlasts_its_timeout_without_streaming_streams(self):
        from omni_prod.stage_routing import MEASUREMENT_PLAN
        real = {OPUS: 'claude-opus-5-5', FABLE: 'claude-fable-5-2', SONNET: 'claude-sonnet-5-5',
                GEMINI_FLASH: 'gemini-3.8-flash', OPUS_5_6: 'claude-opus-5-6', SONNET_5_6: 'claude-sonnet-5-6'}
        needs = set()
        for stage in MEASUREMENT_PLAN.values():
            for name in stage.all_models():
                ep = self.endpoint(real[name])
                if stage.max_tokens_floor * 3600 / 128000 > ep.timeout_seconds:
                    needs.add(real[name])
                    self.assertTrue(ep.stream, f'{real[name]}: {stage.max_tokens_floor} tokens in {ep.timeout_seconds} s')
        self.assertEqual(needs, {'claude-opus-5-6', 'claude-opus-5-5', 'claude-fable-5-2'})

    def test_the_streamed_answer_and_its_usage_reach_the_caller_as_one_answer(self):
        from omni_prod.model_gateway import OpenAICompatibleGateway
        wire = _StreamWire(_stream(['{"ok": ', 'true}']))
        gw = OpenAICompatibleGateway(self.endpoint('claude-opus-5-5'), urlopen=wire.urlopen)
        text = gw.complete(system='s', user='u', max_tokens=32000)
        self.assertEqual(text, '{"ok": true}')
        self.assertIs(wire.bodies[0]['stream'], True)
        self.assertEqual(wire.bodies[0]['max_tokens'], 32000)
        self.assertEqual(wire.timeouts, [300.0])
        self.assertEqual((gw.last_usage.input_tokens, gw.last_usage.output_tokens), (1200, 900))
        self.assertEqual(gw.last_finish_reason, 'end_turn')
        self.assertEqual(gw.last_response_model, 'claude-opus-5-5')

    def test_a_streamed_answer_cut_at_max_tokens_is_continued(self):
        from omni_prod.model_gateway import OpenAICompatibleGateway
        wire = _StreamWire(_stream(['first half, '], stop='max_tokens'), _stream(['second half.']))
        gw = OpenAICompatibleGateway(self.endpoint('claude-fable-5-2'), urlopen=wire.urlopen)
        self.assertEqual(gw.complete(system='s', user='u', max_tokens=16000), 'first half, second half.')
        self.assertEqual(len(wire.bodies), 2)
        self.assertTrue(all(b['stream'] is True for b in wire.bodies))

    def test_an_error_event_a_cut_stream_and_an_endless_stream_fail_loudly(self):
        from omni_prod.model_gateway import ModelGatewayError, ModelHTTPError, OpenAICompatibleGateway, _read_anthropic_stream
        overloaded = {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}
        gw = OpenAICompatibleGateway(self.endpoint('claude-opus-5-5'),
                                     urlopen=_StreamWire(_stream(['par'], extra=(overloaded,))).urlopen)
        with self.assertRaises(ModelHTTPError) as ctx:
            gw.complete(system='s', user='u', max_tokens=100)
        self.assertEqual(ctx.exception.status, 529)       # what the same overload answers without streaming (HTTP 529)
        gw = OpenAICompatibleGateway(self.endpoint('claude-opus-5-5'),
                                     urlopen=_StreamWire(_stream(['par'], stop_event=False)).urlopen)
        with self.assertRaisesRegex(ModelGatewayError, 'before message_stop'):
            gw.complete(system='s', user='u', max_tokens=100)
        ticks = iter(range(0, 10_000, 7))
        with self.assertRaisesRegex(ModelGatewayError, 'passed its 20 s bound'):
            _read_anthropic_stream(io.BytesIO(_stream(['a'] * 50)), wall_seconds=20, clock=lambda: next(ticks))

    def routed(self, wire):
        from decimal import Decimal
        from omni_prod.model_catalog import parse_model_catalog
        from omni_prod.model_gateway import OpenAICompatibleGateway
        from omni_prod.model_policy import ModelUsePolicy
        from omni_prod.model_router import RoutingPolicy
        from omni_prod.routed_gateway import RoutedModelGateway
        raw = (Path(__file__).resolve().parent.parent / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
        entry = next(m for m in parse_model_catalog(raw, {m['api_key_env']: 'k' for m in json.loads(raw)})
                     if m.option.model == 'claude-opus-5-5')
        # the stage-only entry routed as an ordinary one: its real streaming endpoint and its real price
        entry = replace(entry, endpoint=entry.stage_endpoint, option=replace(entry.option, quality=95, enabled=True))
        gw = RoutedModelGateway(
            ranked=(entry,), routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
            policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('50'),
                                  max_external_calls_per_build=100),
            gateway_factory=lambda e: OpenAICompatibleGateway(e, urlopen=wire.urlopen), primary=None, fallback=(),
            transient_retries=2)
        gw.sleep = lambda s: None
        return gw

    def test_a_refusal_in_mid_stream_fails_as_a_refusal_and_its_tokens_are_metered(self):
        """Review of #645, B-1: `stop_reason: refusal` after part of the answer streamed. Before the fix the partial
        text came back as a successful answer (the non-streaming refusal raised). Through the real router: it fails,
        and the attempt is metered from the usage the stream reported, never released."""
        from omni_prod.model_gateway import ModelGatewayError
        wire = _StreamWire(_stream(['<html><body><h1>Half a page'], stop='refusal', out_tokens=400))
        gw = self.routed(wire)
        with self.assertRaisesRegex(ModelGatewayError, 'stop_reason=refusal'):
            gw.complete(system='s', user='u', max_tokens=32000, task='architecture')
        self.assertEqual(len(wire.bodies), 1)
        (record,) = gw.recorder.records
        self.assertEqual(record.outcome, 'error')
        self.assertEqual((record.input_tokens, record.output_tokens), (1200, 400))
        self.assertIsNotNone(record.metered_cost_usd)
        self.assertGreater(record.metered_cost_usd, 0)
        self.assertEqual(gw.state.external_spend_usd, record.metered_cost_usd)

    def test_an_error_event_after_http_200_keeps_the_reservation_and_is_never_recorded_as_free(self):
        """Review of #645, S-1: an `error` event inside a streamed answer comes after HTTP 200, so output may have been
        generated and billed. Before the fix the router took it as an HTTP refusal and recorded $0. The reservation is
        kept (the authorized maximum), as for a stream cut before message_stop."""
        from omni_prod.model_gateway import ModelGatewayError
        overloaded = {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}
        for answer in (_stream(['x' * 3000], extra=(overloaded,)), _stream(['x' * 3000], stop_event=False)):
            gw = self.routed(_StreamWire(answer))
            with self.assertRaisesRegex(ModelGatewayError, 'overloaded_error|before message_stop'):
                gw.complete(system='s', user='u', max_tokens=32000, task='architecture')
            (record,) = gw.recorder.records
            self.assertIsNone(record.metered_cost_usd)
            self.assertGreater(record.authorized_cost_usd, 0)
            self.assertEqual(gw.state.external_spend_usd, record.authorized_cost_usd)

    def test_a_model_without_stream_sends_no_stream_field_and_a_bad_value_is_refused(self):
        from omni_prod.model_catalog import ModelCatalogError, parse_model_catalog
        from omni_prod.model_gateway import ModelEndpoint
        self.assertFalse(self.endpoint('claude-sonnet-5-5').stream)
        base = {'name': 'x-one', 'model': 'm', 'api_key_env': 'PROV_API_KEY', 'quality': 80,
                'base_url': 'https://api.example.com/v1', 'input_per_million': '1', 'output_per_million': '1'}
        parse_model_catalog(json.dumps([{**base, 'api': 'anthropic', 'stream': True}]), {'PROV_API_KEY': 'k'})   # valid
        for bad in ({'stream': 'yes', 'api': 'anthropic'}, {'stream': True}):
            with self.assertRaisesRegex(ModelCatalogError, 'stream must be true or false', msg=repr(bad)):
                parse_model_catalog(json.dumps([{**base, **bad}]), {'PROV_API_KEY': 'k'})
        with self.assertRaises(ValueError):
            ModelEndpoint(name='n', base_url='https://x.invalid', model='m', stream=True)
