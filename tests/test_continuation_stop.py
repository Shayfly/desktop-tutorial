"""Review of #639, finding F1: a stop or a deadline that arrives while a cut answer is being continued.

Before the fix the build's stop hook (BuildControl.before_model_call) raised inside _ContinuationLedger.begin; _attempt
wrapped it into ModelGatewayError, the route loop escalated to the next model (a fresh paid call after the owner pressed
stop), the worker's `except BuildCancelled` was never reached, and the original request's cost was replaced by the
previous continuation's cost counted twice. The REAL path: BuildControl -> RoutedModelGateway -> OpenAICompatibleGateway
-> request.Request, with only the HTTP transport and the build-jobs store faked."""
import json
import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import test_output_continuation as T  # noqa: E402
from omni_prod.build_control import BuildCancelled, BuildControl, BuildDeadline
from omni_prod.intake.reservation_worker import meter

TWO_MODELS = T.CATALOG + [{"name": "m2", "provider": "p", "base_url": "https://p2.example/v1", "model": "m-two",
                           "api_key_env": "PROV_API_KEY", "quality": 85, "input_per_million": "1",
                           "output_per_million": "2", "max_output_tokens": 2000}]


class Wire(T.Wire):
    """Each request reports its own output tokens, so a cost counted twice or lost shows in the total."""

    def __init__(self, script, out_tokens):
        super().__init__(script)
        self.outs = list(out_tokens)

    def urlopen(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode()))
        n = len(self.bodies)
        text, reason = self.script.pop(0)
        return T._Resp(json.dumps({'id': f'r{n}', 'model': 'm', 'choices': [{'message': {'content': text},
                                                                             'finish_reason': reason}],
                                   'usage': {'prompt_tokens': 200, 'completion_tokens': self.outs[n - 1]}}).encode())


class Jobs:
    """The build-jobs store: the owner presses stop before model call number `stop_at`."""

    def __init__(self, stop_at):
        self.stop_at, self.asked, self.events = stop_at, 0, []

    def cancel_requested(self, build_id):
        self.asked += 1
        return self.asked >= self.stop_at

    def add_event(self, build_id, kind, message):
        self.events.append(kind)


def _gateway(wire, catalog, control):
    T.CATALOG, saved = catalog, T.CATALOG
    try:
        gw = T.routed(wire)
    finally:
        T.CATALOG = saved
    gw.before_call = control.before_model_call
    return gw


def _cost(out_tokens):
    return (Decimal(200) * 1 + Decimal(out_tokens) * 2) / Decimal(1_000_000)


def test_a_stop_during_the_second_continuation_reaches_the_worker_and_each_request_is_priced_once():
    # call 1 = the original request (100 out), call 2 = continuation #1 (1000 out), call 3 = continuation #2: stop
    wire = Wire([('{"a": "x', 'length'), ('yyyy', 'length'), ('"}', 'stop')], out_tokens=[100, 1000, 100])
    control = BuildControl(Jobs(stop_at=3), 'b1')
    gw = _gateway(wire, T.CATALOG, control)
    with pytest.raises(BuildCancelled, match='stopped by its owner'):
        gw.complete_json(system='s', user='u', max_tokens=500, call_id='c1')
    assert len(wire.bodies) == 2                                     # no request after the stop
    records = gw.recorder.records
    assert [r.metered_cost_usd for r in records] == [_cost(100), _cost(1000)]
    m = meter(gw, {'max_tokens': 2000}, call_id='c1')
    assert m['actual_usd'] == _cost(100) + _cost(1000)               # what the provider billed, once each
    assert sorted(u.output_tokens for u in gw.usage.events()) == [100, 1000]
    assert 'BuildCancelled' in records[0].failure_reason


def test_a_stop_during_a_continuation_does_not_escalate_to_the_next_model():
    wire = Wire([('{"a": "x', 'length'), ('{"b": 1}', 'stop')], out_tokens=[100, 100])
    control = BuildControl(Jobs(stop_at=2), 'b1')
    gw = _gateway(wire, TWO_MODELS, control)
    with pytest.raises(BuildCancelled):
        gw.complete_json(system='s', user='u', max_tokens=500, call_id='c1')
    assert [b['model'] for b in wire.bodies] == ['m-one']            # m-two was never contacted
    assert gw.state.external_calls == 1


def test_a_deadline_during_a_continuation_ends_the_call_as_a_deadline():
    ticks = iter([0, 0, 10 ** 6, 10 ** 6, 10 ** 6])
    control = BuildControl(Jobs(stop_at=99), 'b1', clock=lambda: next(ticks))
    wire = Wire([('{"a": "x', 'length'), ('{"b": 1}', 'stop')], out_tokens=[100, 100])
    gw = _gateway(wire, TWO_MODELS, control)
    with pytest.raises(BuildDeadline):
        gw.complete_json(system='s', user='u', max_tokens=500, call_id='c1')
    assert [b['model'] for b in wire.bodies] == ['m-one']
    assert [r.metered_cost_usd for r in gw.recorder.records] == [_cost(100)]
