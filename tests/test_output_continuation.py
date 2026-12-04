"""Owner order 2026-11-29: no output limit stops an agent. A cut answer is continued, bounded, and every continuation
is authorized against the dollar budget and metered in the attempt ledger. The REAL path: RoutedModelGateway ->
OpenAICompatibleGateway -> request.Request, with only the HTTP transport faked."""
import io
import json
import logging
import os
from decimal import Decimal
from unittest import mock

import pytest

from omni_prod import output_continuation as OC
from omni_prod.intake.reservation_worker import meter
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_gateway import OpenAICompatibleGateway
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

CATALOG = [{"name": "m1", "provider": "p", "base_url": "https://p.example/v1", "model": "m-one", "api_key_env": "PROV_API_KEY",
            "quality": 90, "input_per_million": "1", "output_per_million": "2", "max_output_tokens": 2000}]


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Wire:
    """The fake provider: answers from a script, records every request body."""

    def __init__(self, script, out_tokens=100, limit=60):
        self.script, self.bodies, self.out_tokens, self.limit = list(script), [], out_tokens, limit

    def urlopen(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode()))
        if len(self.bodies) > self.limit:
            raise TimeoutError('runaway loop')
        text, reason = self.script.pop(0) if self.script else ('x' * 30, 'length')
        return _Resp(json.dumps({'id': f'r{len(self.bodies)}', 'model': 'm-one',
                                 'choices': [{'message': {'content': text}, 'finish_reason': reason}],
                                 'usage': {'prompt_tokens': 200, 'completion_tokens': self.out_tokens}}).encode())


def routed(wire, budget='1.00', calls=50):
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True,
                            external_budget_usd=Decimal(budget), max_external_calls_per_build=calls)
    return RoutedModelGateway(
        ranked=parse_model_catalog(json.dumps(CATALOG), {'PROV_API_KEY': 'k'}), routing_policy=RoutingPolicy(minimum_quality=70),
        policy=policy, gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=wire.urlopen))


PARTS = [('{"title": "Caf', 'length'), ('e Aroma", "items": [1, 2,', 'length'), (' 3], "tail": "', 'length'),
         ('done"}', 'stop')]


def test_a_long_answer_across_three_continuations_completes_and_is_metered(caplog):
    wire = Wire(PARTS)
    gw = routed(wire)
    caplog.set_level(logging.WARNING)
    out = gw.complete_json(system='s', user='u', max_tokens=500, call_id='call-1')
    assert out == {'title': 'Café Aroma'.replace('é', 'e'), 'items': [1, 2, 3], 'tail': 'done'}
    assert len(wire.bodies) == 4
    # the model's own maximum (2000) was asked for, not the 500 the call site requested
    assert {b['max_tokens'] for b in wire.bodies} == {2000}
    # a continuation carries what was written so far and the instruction to go on
    second = wire.bodies[1]['messages']
    assert second[-2] == {'role': 'assistant', 'content': PARTS[0][0]}
    assert second[-1] == {'role': 'user', 'content': OC.CONTINUE_USER}
    assert sum('MODEL_OUTPUT_CONTINUED' in r.getMessage() for r in caplog.records) == 3
    assert not any('MODEL_OUTPUT_TRUNCATED_FINAL' in r.getMessage() for r in caplog.records)
    # metered: four provider attempts under one call id, each priced from its own usage
    m = meter(gw, {'max_tokens': 2000}, call_id='call-1')
    assert m['attempts'] == 4 and m['contacted']
    one = (Decimal(200) * Decimal(1) + Decimal(100) * Decimal(2)) / Decimal(1_000_000)
    assert m['actual_usd'] == one * 4
    assert gw.state.external_calls == 4
    assert [r.outcome for r in gw.recorder.records] == ['ok'] * 4
    assert sum('continuation #' in (r.selection_reason or '') for r in gw.recorder.records) == 3


def test_the_loop_guard_stops_and_says_so(caplog):
    wire = Wire([])                                   # the provider never stops cutting
    gw = routed(wire)
    caplog.set_level(logging.WARNING)
    endpoint = gw.ranked[0].endpoint
    client = OpenAICompatibleGateway(endpoint, urlopen=wire.urlopen)
    text = client.complete(system='s', user='u', max_tokens=100)
    assert len(wire.bodies) == 1 + OC.DEFAULT_MAX_CONTINUATIONS == 9
    assert client.last_continuations == 8 and text.startswith('x' * 30)
    final = [r.getMessage() for r in caplog.records if 'MODEL_OUTPUT_TRUNCATED_FINAL' in r.getMessage()]
    assert len(final) == 1 and 'bound of 8' in final[0]


def test_the_bound_is_configurable_and_an_unknown_value_raises():
    wire = Wire([])
    client = OpenAICompatibleGateway(routed(wire).ranked[0].endpoint, urlopen=wire.urlopen)
    with mock.patch.dict(os.environ, {OC.ENV_MAX: '2'}):
        client.complete(system='s', user='u')
    assert len(wire.bodies) == 3
    for bad in ('many', '-1', '65'):
        with mock.patch.dict(os.environ, {OC.ENV_MAX: bad}), pytest.raises(ValueError):
            OC.max_continuations()


def test_continuation_without_a_router_still_sums_the_usage():
    wire = Wire(PARTS)
    client = OpenAICompatibleGateway(routed(wire).ranked[0].endpoint, urlopen=wire.urlopen)
    client.complete(system='s', user='u')
    assert client.last_usage.output_tokens == 400 and client.last_usage.input_tokens == 800


def test_the_dollar_cap_still_binds_and_is_named(caplog):
    wire = Wire([('{"a": "', 'length')] + [('b', 'length')] * 5, out_tokens=2000)
    # one call at the model maximum (2000 out) is about $0.004; the budget leaves room for the first call only
    gw = routed(wire, budget='0.0045')
    caplog.set_level(logging.WARNING)
    with pytest.raises(Exception):
        gw.complete_json(system='s', user='u', call_id='c')   # cut JSON is rejected after the cap stopped the loop
    assert len(wire.bodies) == 1
    final = [r.getMessage() for r in caplog.records if 'MODEL_OUTPUT_TRUNCATED_FINAL' in r.getMessage()]
    assert final and 'the build budget $0.0045' in final[0] and 'spent or reserved so far' in final[0]


def test_a_json_document_left_open_is_continued_even_when_the_provider_says_stop():
    wire = Wire([('{"a": [1, 2', 'stop'), (', 3]}', 'stop')])
    gw = routed(wire)
    assert gw.complete_json(system='s', user='u', call_id='c') == {'a': [1, 2, 3]}
    assert len(wire.bodies) == 2


def test_stitch_drops_a_repeated_beginning_and_json_detector():
    assert OC.stitch('hello wide world, this is', 'world, this is the end') == 'hello wide world, this is the end'
    assert OC.stitch('abc', 'def') == 'abcdef'
    assert OC.json_is_unfinished('{"a": "b') and OC.json_is_unfinished('[1, {')
    assert not OC.json_is_unfinished('{"a": "}"}') and not OC.json_is_unfinished('plain prose')


def test_continuations_do_not_count_toward_the_call_limit():
    """Owner 2026-11-29: a build never stops because a model's answer was long. The call limit counts the ORIGINAL call;
    the continuations are priced and recorded but are part of it."""
    wire = Wire(PARTS + [('{"b": 1}', 'stop')])
    gw = routed(wire, calls=2)
    assert gw.complete_json(system='s', user='u', call_id='one')['tail'] == 'done'
    assert (gw.state.external_calls, gw.state.continuation_calls) == (4, 3)      # accounted: four priced attempts
    assert gw.complete_json(system='s', user='u', call_id='two') == {'b': 1}      # the second original call (limit 2)
    with pytest.raises(Exception, match='call limit exceeded'):                   # a third original call is the limit
        gw.complete_json(system='s', user='u', call_id='three')


def test_a_route_is_never_authorized_above_the_budget_that_is_left():
    """A conversation turn is reserved by its quote: asking for the model maximum must not make the worst case exceed
    it. The output is the largest allowance the budget covers, never below what the call site asked."""
    gw = routed(Wire([]), budget='0.0015')              # the model maximum (2000 out) alone would cost ~$0.004
    (route, kw, _), = gw.ranked_routes({'system': 's', 'user': 'u', 'max_tokens': 500})
    assert route.max_estimated_cost_usd <= Decimal('0.0015')
    assert 500 <= kw['max_tokens'] < 2000
