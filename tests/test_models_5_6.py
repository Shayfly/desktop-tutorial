"""The owner's code writer on Opus 5.6 and his first repair on Sonnet 5.6 (the owner, 2026-12-22; stage_routing).

Everything here is the real path: the shipped catalog, stage_routing.bind with the real account gate, the real router, the
real ledger and the real gateway. What is asserted is the HTTP body that leaves the process. Only urlopen is a double, and
it is strict: it answers 400 to every parameter the documentation says the named model refuses, so a body the provider
would reject can not pass here. No paid call has been made: that the live API accepts these bodies is NOT proved.
Mutations: tests/negative_controls/models_5_6.json.
"""
from __future__ import annotations

import io
import json
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError

import pytest

from omni_prod import stage_routing as S
from omni_prod.agentic_repair import ACTION_SCHEMA, AgenticRepairAgent
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_agents import RepairAgent
from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_gateway import ModelGatewayError, OpenAICompatibleGateway
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.repository_patch import parse_patch
from omni_prod.routed_gateway import RoutedModelGateway
from omni_prod.site_content import page_developer
from tests.test_stage_routing import OWNER, _Ctx, _on, _stream

O56, S56, O55, S55, FABLE = ('claude-opus-5-6', 'claude-sonnet-5-6', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-fable-5-2')
ALWAYS_THINKING = (O56, S56, O55, FABLE)
CATALOG = (Path(__file__).resolve().parents[1] / 'infra/worker-host/model-catalog.json').read_text(encoding='utf-8')
PRICE = {O56: (4, 20), S56: (2, 10), O55: (4, 20), S55: (2, 10), FABLE: (8, 40)}


def _refused_parameter(body: dict) -> str | None:
    """What the Messages API documents as a 400 for this model (platform.claude.com, read 2026-12-22)."""
    thinking = (body.get('thinking') or {}).get('type')
    if body['model'] in ALWAYS_THINKING and thinking not in (None, 'adaptive'):
        return f'thinking.type {thinking}'
    if set(body) & {'temperature', 'top_p', 'top_k', 'tool_choice'}:
        return 'sampling or forced tool_choice'
    if body['messages'][-1]['role'] != 'user':
        return 'assistant prefill'
    if body['max_tokens'] > 128000:
        return 'max_tokens'
    return None


class Wire:
    """`fail[model]`: an HTTP status, or the stop_reason of an HTTP 200 answer; any other model answers {"ok": true}."""

    def __init__(self, **fail):
        self.fail, self.bodies = {k.replace('_', '-'): v for k, v in fail.items()}, []

    def urlopen(self, req, timeout=None):
        body = json.loads(req.data)
        self.bodies.append(body)
        how = self.fail.get(body['model'])
        refused = _refused_parameter(body)
        if refused or isinstance(how, int):
            raise HTTPError(req.full_url, 400 if refused else how, 'refused', {}, io.BytesIO((refused or 'no').encode()))
        text, stop = ('{"ok": ', how) if how else (self.answer(), 'end_turn')       # a failed answer is cut JSON
        if body.get('stream'):
            raw = _stream([text], stop=stop, model=body['model'])
        else:
            raw = json.dumps({'model': body['model'], 'content': [{'type': 'text', 'text': text}], 'stop_reason': stop,
                              'usage': {'input_tokens': 1200, 'output_tokens': 900}}).encode()
        resp = io.BytesIO(raw)
        resp.headers = {}
        return _Ctx(resp)

    def answer(self):
        return '{"ok": true}'

    @property
    def models(self):
        return [b['model'] for b in self.bodies]


def _gateway(wire, account=OWNER):
    catalog = parse_model_catalog(CATALOG, {m['api_key_env']: 'k' for m in json.loads(CATALOG)})
    gw = RoutedModelGateway(
        ranked=catalog, routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
        policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('25'),
                              max_external_calls_per_build=400),
        gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=wire.urlopen), primary=None, fallback=(),
        transient_retries=0)
    with _on():
        S.bind(gw, account, {})
    return gw


def _repair(gw):
    return gw.complete_json(system='s', user='u', max_tokens=32000, task='repair', schema=ACTION_SCHEMA)


FAILURES = (400, 404, 503, 529, 'refusal', 'schema_enforcement_failed')


class _Spec:
    summary = 'a page'

    def to_dict(self):
        return {'title': 'T'}


class _Step(Wire):
    """The repairer's own actions, in order; the wire stays as strict as Wire."""

    def __init__(self, *actions, **fail):
        super().__init__(**fail)
        self.actions = list(actions)

    def answer(self):
        return json.dumps(self.actions.pop(0))


def _edit(n):
    return {'action': 'edit', 'edits': [{'path': 'app.py', 'old': f'V = {n}', 'new': f'V = {n + 1}'}], 'files': []}


def _repairer(gw):
    tagged = TaskTaggedGateway(gw, 'repair')
    return AgenticRepairAgent(tagged, fallback=RepairAgent(tagged), max_steps=6)


class TheFirstRepairRound(unittest.TestCase):
    """The owner asked that Sonnet 5.6 REPAIRS. A round of the real agentic repairer is several calls: read, edit, submit."""

    READ, SUBMIT = {'action': 'read', 'paths': ['app.py']}, {'action': 'submit', 'note': 'fixed'}

    def engine(self, gw, *reports):
        reports = list(reports)                      # each: what the checks say ('' = pass); the same text twice is no progress
        executor = SimpleNamespace(execute=lambda **k: ExecutionReport(
            not reports[0], tuple(AcceptanceFailure('A1', m, 'app.py:1') for m in (reports.pop(0),) if m), 'checked'))
        return AutonomousProductEngine(architect=SimpleNamespace(create_spec=lambda *a, **k: _Spec()), generator=SimpleNamespace(
            generate=lambda *a, **k: parse_patch({'files': [{'path': 'app.py', 'content': 'V = 1\n'}]})),
            repairer=_repairer(gw), executor=executor, max_repair_rounds=3)

    def test_every_call_of_round_one_is_sonnet_5_6_and_round_two_is_opus_5_5(self):
        wire = _Step(self.READ, _edit(1), self.SUBMIT, self.READ, _edit(2), self.SUBMIT)
        gw = _gateway(wire)
        with mock.patch.dict('os.environ', {'OMNI_ROUND_PREFLIGHT': '0'}):
            result = self.engine(gw, 'V is 1', 'V is 2', '').build('a page')
        self.assertEqual((result.repair_rounds, result.repository['app.py']), (2, 'V = 3\n'))
        self.assertEqual(wire.models, [S56] * 3 + [O55] * 3)
        self.assertIn('call #3 (repair round 1)', gw.recorder.records[2].selection_reason)

    def test_the_engines_preflight_fix_is_sonnet_5_6_and_round_one_is_still_sonnet_5_6(self):
        broken = {'action': 'edit', 'edits': [{'path': 'app.py', 'old': 'V = (', 'new': 'V = 1'}], 'files': []}
        wire = _Step(broken, self.SUBMIT, _edit(1), self.SUBMIT)
        gw = _gateway(wire)
        engine = self.engine(gw, 'V is 1', '')
        engine.generator.generate = lambda *a, **k: parse_patch({'files': [{'path': 'app.py', 'content': 'V = (\n'}]})
        result = engine.build('a page')
        self.assertEqual((result.repair_rounds, result.repository['app.py']), (1, 'V = 2\n'))
        self.assertEqual(wire.models, [S56] * 4)

    def test_a_failed_call_inside_round_one_falls_back_and_the_next_call_is_sonnet_5_6_again(self):
        wire = _Step(self.READ, _edit(1), self.SUBMIT)
        gw = _gateway(wire)
        repairer = _repairer(gw)
        S.begin_repair_round(repairer, 1)
        real, seen = wire.urlopen, []

        def once(req, timeout=None):               # the second Sonnet 5.6 request of the round is overloaded
            seen.append(json.loads(req.data)['model'])
            wire.fail = {S56: 529} if seen.count(S56) == 2 and seen[-1] == S56 else {}
            return real(req, timeout)
        gw.gateway_factory = lambda ep: OpenAICompatibleGateway(ep, urlopen=once)
        repairer.repair(spec=_Spec(), repo_summary={'_repository': {'app.py': 'V = 1\n'}}, failures=[{'message': 'x'}])
        self.assertEqual(wire.models, [S56, S56, S55, S56])

    def test_a_preflight_fix_uses_up_no_round_and_a_resumed_round_two_stays_round_two(self):
        gw = _gateway(Wire())
        repairer = _repairer(gw)
        for number, model in ((0, S56), (1, S56), (1, S56), (2, O55), (None, O55)):
            S.begin_repair_round(repairer, number)
            _repair(gw)
            self.assertEqual(gw.recorder.records[-1].model, model, number)
        self.assertEqual(gw.repair_round, 3)
        fresh = _gateway(Wire())                    # another worker took the build over in round 2
        S.begin_repair_round(_repairer(fresh), 2)
        _repair(fresh)
        self.assertEqual(fresh.recorder.records[-1].model, O55)
        with self.assertRaises(ValueError):
            gw.begin_repair_round(-1)


class TheRequestThatIsSent(unittest.TestCase):
    def test_the_owners_code_goes_to_opus_5_6_at_medium_with_no_thinking_field(self):
        wire = Wire()
        self.assertEqual(_gateway(wire).complete_json(system='s', user='u', max_tokens=40000, task='codegen'), {'ok': True})
        (body,) = wire.bodies
        self.assertEqual(body['model'], O56)
        self.assertEqual(body['output_config'], {'effort': 'medium'})
        self.assertEqual((body['max_tokens'], body['stream']), (128000, True))
        self.assertEqual(set(body), {'model', 'system', 'messages', 'max_tokens', 'stream', 'output_config'})

    def test_the_first_repair_goes_to_sonnet_5_6_at_low_with_the_schema_and_no_between_tools(self):
        wire = Wire()
        gw = _gateway(wire)
        self.assertEqual(_repair(gw), {'ok': True})
        (body,) = wire.bodies
        self.assertEqual(body['model'], S56)
        self.assertNotIn('thinking', body)
        self.assertEqual(body['output_config'], {'format': {'type': 'json_schema', 'schema': ACTION_SCHEMA}, 'effort': 'low'})
        self.assertEqual((body['max_tokens'], body['stream']), (32000, True))

    def test_a_small_repair_call_leaves_sonnet_5_6_room_to_think_and_the_fallback_keeps_the_stage_floor(self):
        wire = Wire(claude_sonnet_5_6=404)
        _gateway(wire).complete_json(system='s', user='u', max_tokens=2000, task='repair')
        self.assertEqual([(b['model'], b['max_tokens']) for b in wire.bodies], [(S56, 16000), (S55, 8000)])

    def test_the_second_repair_the_review_and_the_architecture_are_as_they_were(self):
        wire = Wire()
        gw = _gateway(wire)
        for task in ('architecture', 'review'):
            gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
        _repair(gw)
        _repair(gw)
        self.assertEqual(wire.models, [FABLE, O55, S56, O55])
        for body in (wire.bodies[0], wire.bodies[1], wire.bodies[3]):
            self.assertNotIn('effort', body.get('output_config') or {})
            self.assertNotIn('thinking', body)

    def test_the_evidence_states_who_repairs_and_the_one_constant_moves_the_later_repairs(self):
        repair = S.StagePlan(dict(S.MEASUREMENT_PLAN)).evidence()['stages']['repair']       # what is in force today
        self.assertEqual((repair['models'], repair['then'], repair['after_rounds'], repair['model_effort']),
                         ([S.SONNET_5_6, S.SONNET, S.OPUS], [S.OPUS, S.SONNET], 1, {S.SONNET_5_6: 'low'}))
        self.assertEqual(S.repair_stage(S.LATER_REPAIR_MODEL), S.MEASUREMENT_PLAN['repair'])
        wire = Wire(claude_opus_5_6=529)                                                    # the move, if he orders it
        with mock.patch.dict(S.MEASUREMENT_PLAN, {'repair': S.repair_stage(S.OPUS_5_6)}):
            gw = _gateway(wire)
        _repair(gw)
        _repair(gw)
        self.assertEqual([(b['model'], b['output_config'].get('effort')) for b in wire.bodies],
                         [(S56, 'low'), (O56, 'medium'), (O55, None)])

    def test_a_small_exact_cap_leaves_room_to_think_on_5_6_and_stays_as_it_was_on_the_fallback(self):
        # the crew's stylesheet calls state exactly 6,000 tokens, sized for effort low; thinking counts inside max_tokens
        wire = Wire(claude_opus_5_6=404)
        _gateway(wire).complete_json(system='s', user='u', max_tokens=6000, task='codegen', exact_cap=True)
        self.assertEqual([(b['model'], b['max_tokens']) for b in wire.bodies], [(O56, 12000), (O55, 6000)])
        # the floor must not make the page developer's own ceiling the thing that stops a build: every one of its calls, at
        # full output and 8,000 input tokens each, fits (a floor of 16,000 did not: 4.93 USD of 4.00)
        worst = (Decimal(8000) * PRICE[O56][0] + Decimal(wire.bodies[0]['max_tokens']) * PRICE[O56][1]) / 1_000_000
        self.assertLessEqual(page_developer.MAX_CALLS * worst, page_developer.MAX_COST_USD)

    def test_another_account_sends_exactly_what_it_sent_before(self):
        wire = Wire()
        gw = _gateway(wire, 'usr_someone_else')
        self.assertIsNone(gw.stage_plan)
        for task in ('architecture', 'codegen', 'review'):
            gw.complete_json(system='s', user='u', max_tokens=2000, task=task)
        _repair(gw)
        self.assertEqual(wire.models[0], O55)                     # every customer's architect, unchanged
        self.assertNotIn('output_config', wire.bodies[0])
        self.assertFalse({O56, S56} & set(wire.models), wire.models)
        self.assertEqual(wire.models[1], S55)
        self.assertEqual(wire.bodies[1]['thinking'], {'type': 'between_tools'})
        self.assertNotIn('output_config', wire.bodies[1])


def _check_ledger(gw, wire, failure):
    """One attempt per request, the failure said aloud, every billed token counted once and nothing else kept."""
    records = gw.recorder.records
    assert [r.model for r in records] == wire.models
    assert [r.outcome for r in records] == ['error', 'ok']
    assert str(failure) in records[0].failure_reason
    assert str(failure) in next(e for e in gw.events if not e.ok).error

    def cost(model):
        return (Decimal(1200) * PRICE[model][0] + Decimal(900) * PRICE[model][1]) / 1_000_000
    expected = [Decimal(0) if isinstance(failure, int) else cost(records[0].model), cost(records[1].model)]
    assert [r.metered_cost_usd for r in records] == expected
    assert gw.state.external_spend_usd == sum(expected)


@pytest.mark.parametrize('failure', FAILURES)
def test_opus_5_6_failing_is_served_by_opus_5_5_at_low(failure):
    wire = Wire(claude_opus_5_6=failure)
    gw = _gateway(wire)
    assert gw.complete_json(system='s', user='u', max_tokens=40000, task='codegen') == {'ok': True}
    assert wire.models == [O56, O55]
    assert wire.bodies[1]['output_config'] == {'effort': 'low'}
    assert 'thinking' not in wire.bodies[1]
    _check_ledger(gw, wire, failure)


def test_when_both_opus_models_fail_fable_writes_the_code_at_low():
    wire = Wire(claude_opus_5_6=529, claude_opus_5_5=529)
    assert _gateway(wire).complete_json(system='s', user='u', max_tokens=40000, task='codegen') == {'ok': True}
    assert [(b['model'], b['output_config']) for b in wire.bodies] == [
        (O56, {'effort': 'medium'}), (O55, {'effort': 'low'}), (FABLE, {'effort': 'low'})]


@pytest.mark.parametrize('failure', FAILURES)
def test_sonnet_5_6_failing_is_served_by_sonnet_5_5_with_its_own_parameters(failure):
    wire = Wire(claude_sonnet_5_6=failure)
    gw = _gateway(wire)
    assert _repair(gw) == {'ok': True}
    assert wire.models == [S56, S55]
    assert wire.bodies[1]['thinking'] == {'type': 'between_tools'}
    assert wire.bodies[1]['output_config'] == {'format': {'type': 'json_schema', 'schema': ACTION_SCHEMA}}
    _check_ledger(gw, wire, failure)


def test_a_schema_failure_is_never_continued_and_ends_after_one_try_per_model():
    # the answer is cut JSON: before 2026-12-22 it read as "unfinished" and was sent to be continued and stitched
    wire = Wire(**{m.replace('-', '_'): 'schema_enforcement_failed' for m in (S56, S55, O55)})
    gw = _gateway(wire)
    with pytest.raises(ModelGatewayError, match='schema_enforcement_failed'):
        _repair(gw)
    assert wire.models == [S56, S55, O55]
    assert all(len(b['messages']) == 1 for b in wire.bodies)
    assert all(r.metered_cost_usd > 0 for r in gw.recorder.records)


if __name__ == '__main__':
    unittest.main()
