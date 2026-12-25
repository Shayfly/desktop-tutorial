"""V10 (owner plan section 10): a build must not die because the model spent its WHOLE output allowance on thinking and
returned no text (bld_21b7922e, 2026-12-13: Opus 5.5 and Fable 5.2, 128000 tokens each, stop_reason=max_tokens, no text).
There is no text to continue from, so the one recovery is the same request at low effort, as continuation #1: same bound
(OMNI_MODEL_MAX_CONTINUATIONS), same budget authorization and ledger. A budget refusal stays a stop (not a "cut"), and a
failed retry keeps the failure loud and typed (ModelOutputExhausted), so the router moves on and the build says
model_output_exhausted. REAL path: OpenAICompatibleGateway.complete -> request.Request, only the transport is scripted."""
import io
import json
import logging
from decimal import Decimal

import pytest

from omni_prod import output_continuation as OC
from omni_prod.model_gateway import (ModelEndpoint, ModelGatewayError, ModelOutputExhausted, OpenAICompatibleGateway)

THINK = ([{'type': 'thinking', 'thinking': 'hmm'}], 'max_tokens')          # all thinking, cap spent
CUT = ([{'type': 'text', 'text': '{"a": '}], 'max_tokens')                 # some text, cap spent
TAIL = ([{'type': 'text', 'text': '1}'}], 'end_turn')                     # what follows CUT
DONE = ([{'type': 'text', 'text': '{"a": 1}'}], 'end_turn')


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def gateway(script, *, model='claude-opus-5-5', effort=None, bound=None):
    sent, answers = [], list(script)

    def urlopen(req, timeout=None):
        sent.append(json.loads(req.data.decode('utf-8')))
        if len(sent) > 12:
            raise TimeoutError('runaway loop')
        content, stop = answers.pop(0)
        return _Resp(json.dumps({'content': content, 'stop_reason': stop,
                                 'usage': {'input_tokens': 10, 'output_tokens': 100}}).encode())
    ep = ModelEndpoint(name='m', base_url='https://example.invalid/v1', model=model, api_style='anthropic', effort=effort)
    gw = OpenAICompatibleGateway(ep, urlopen=urlopen)
    gw.continuation_bound = bound
    return gw, sent


def test_an_answer_that_was_all_thinking_is_retried_at_low_effort_and_returned(caplog):
    gw, sent = gateway([THINK, DONE])
    caplog.set_level(logging.WARNING)
    assert gw.complete(system='s', user='u') == '{"a": 1}'
    assert len(sent) == 2
    assert 'output_config' not in sent[0]
    assert sent[1]['output_config'] == {'effort': 'low'}
    assert sent[1]['messages'] == sent[0]['messages']           # no text yet: the same request, no "continue" turn
    assert sum('MODEL_OUTPUT_CONTINUED' in r.getMessage() for r in caplog.records) == 1
    assert gw.last_continuations == 1
    # both requests are metered: the one that was all thinking is not lost
    assert gw.last_usage.output_tokens == 200


def test_the_retry_replaces_a_higher_effort_and_keeps_the_json_schema_format():
    gw, sent = gateway([THINK, DONE], effort='high')
    gw.complete_json(system='s', user='u', schema={'type': 'object'})
    assert sent[0]['output_config']['effort'] == 'high'
    assert sent[1]['output_config']['effort'] == 'low'
    assert sent[1]['output_config']['format']['schema'] == {'type': 'object'}      # the grammar was never "so_far"


def test_a_retry_that_is_cut_with_text_is_continued_as_usual_inside_the_same_bound():
    gw, sent = gateway([THINK, CUT, TAIL])
    assert gw.complete_json(system='s', user='u') == {'a': 1}
    assert len(sent) == 3
    assert sent[2]['messages'][-2] == {'role': 'assistant', 'content': '{"a": '}
    assert sent[2]['messages'][-1] == {'role': 'user', 'content': OC.CONTINUE_USER}
    assert gw.last_continuations == 2


def test_a_retry_that_is_all_thinking_again_stays_loud_and_typed_and_is_one_request_only():
    gw, sent = gateway([THINK, THINK])
    with pytest.raises(ModelOutputExhausted) as ctx:
        gw.complete(system='s', user='u')
    assert len(sent) == 2                                        # one retry, not a loop
    assert 'stop_reason=max_tokens' in str(ctx.value) and 'retry at effort low' in str(ctx.value)


def test_the_continuation_bound_binds_the_retry_too():
    gw, sent = gateway([THINK], bound=0)
    with pytest.raises(ModelOutputExhausted) as ctx:
        gw.complete(system='s', user='u')
    assert len(sent) == 1
    assert 'retry' not in str(ctx.value)                         # nothing was retried, so the message must not say so


@pytest.mark.parametrize('model,effort', [('claude-sonnet-5-5', None), ('claude-opus-5-5', 'low')], ids=['no-effort-model', 'already-low'])
def test_nothing_to_lower_means_the_old_behaviour_one_request_and_the_typed_error(model, effort):
    gw, sent = gateway([THINK], model=model, effort=effort)
    with pytest.raises(ModelOutputExhausted):
        gw.complete(system='s', user='u')
    assert len(sent) == 1


def test_other_empty_answers_are_not_retried():
    gw, sent = gateway([([{'type': 'thinking', 'thinking': ''}], 'end_turn')])
    with pytest.raises(ModelGatewayError) as ctx:
        gw.complete(system='s', user='u')
    assert not isinstance(ctx.value, ModelOutputExhausted)
    assert len(sent) == 1


class Ledger:
    """The router's continuation ledger, reduced to what the gateway sees: begin() may refuse; end() records."""

    def __init__(self, refuse=False):
        self.refuse, self.begun, self.ended = refuse, [], []

    def begin(self, n, **kw):
        if self.refuse:
            raise OC.ContinuationRefused('external budget exceeded')
        self.begun.append((n, kw['so_far']))
        return ('ticket', n)

    def end(self, ticket, usage, reason, elapsed, exc):
        self.ended.append((ticket, reason, exc))


def test_a_budget_refusal_is_a_stop_not_a_retry_and_names_itself(caplog):
    gw, sent = gateway([THINK])
    gw.continuation_ledger = Ledger(refuse=True)
    caplog.set_level(logging.ERROR)
    with pytest.raises(ModelOutputExhausted) as ctx:
        gw.complete(system='s', user='u')
    assert len(sent) == 1                                        # no request beyond what the budget authorized
    assert 'external budget exceeded' in str(ctx.value)
    assert any('MODEL_OUTPUT_TRUNCATED_FINAL' in r.getMessage() for r in caplog.records)


def test_with_the_routers_ledger_the_retry_is_authorized_and_recorded_as_its_own_attempt():
    gw, sent = gateway([THINK, DONE])
    gw.continuation_ledger = ledger = Ledger()
    assert gw.complete(system='s', user='u') == '{"a": 1}'
    assert ledger.begun == [(1, '')] and len(ledger.ended) == 1 and ledger.ended[0][2] is None
    assert len(sent) == 2


# ---- review of #820 (orchestrator): the answer WITH text is unchanged, and the REAL ledger carries the money ----------

from omni_prod.model_catalog import parse_model_catalog                 # noqa: E402
from omni_prod.model_policy import ModelUsePolicy                       # noqa: E402
from omni_prod.model_router import RoutingPolicy                        # noqa: E402
from omni_prod.routed_gateway import RoutedModelGateway                 # noqa: E402

OPUS = [{"name": "opus", "provider": "anthropic", "base_url": "https://p.example/v1", "model": "claude-opus-5-5",
         "api": "anthropic", "api_key_env": "PROV_API_KEY", "quality": 90, "input_per_million": "4",
         "output_per_million": "20", "max_output_tokens": 2000}]


def routed(script, budget='1.00'):
    sent, answers = [], list(script)

    def urlopen(req, timeout=None):
        sent.append(json.loads(req.data.decode('utf-8')))
        if len(sent) > 12:
            raise TimeoutError('runaway loop')
        content, stop = answers.pop(0)
        return _Resp(json.dumps({'content': content, 'stop_reason': stop, 'model': 'claude-opus-5-5',
                                 'usage': {'input_tokens': 200, 'output_tokens': 2000}}).encode())
    policy = ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal(budget),
                            max_external_calls_per_build=50)
    gw = RoutedModelGateway(ranked=parse_model_catalog(json.dumps(OPUS), {'PROV_API_KEY': 'k'}),
                            routing_policy=RoutingPolicy(minimum_quality=70), policy=policy,
                            gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=urlopen))
    return gw, sent


def test_a_cut_answer_with_text_is_continued_without_any_effort_and_the_first_request_has_none():
    gw, sent = gateway([CUT, TAIL])                       # endpoint effort None, a model that takes an effort
    assert gw.complete_json(system='s', user='u') == {'a': 1}
    assert len(sent) == 2
    assert all('output_config' not in body for body in sent)       # the low-effort retry is for "no text" only


def test_a_cut_answer_with_text_keeps_the_endpoints_own_effort_in_the_continuation():
    gw, sent = gateway([CUT, TAIL], effort='high')
    gw.complete_json(system='s', user='u')
    assert [b['output_config']['effort'] for b in sent] == ['high', 'high']


def test_another_api_style_that_comes_back_empty_is_never_sent_an_effort():
    sent = []

    def urlopen(req, timeout=None):
        sent.append(json.loads(req.data.decode('utf-8')))
        return _Resp(json.dumps({'choices': [{'message': {'content': ''}, 'finish_reason': 'length'}],
                                 'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}).encode())
    ep = ModelEndpoint(name='m', base_url='https://example.invalid/v1', model='claude-opus-5-5', api_style='openai')
    with pytest.raises(ModelGatewayError) as ctx:
        OpenAICompatibleGateway(ep, urlopen=urlopen).complete(system='s', user='u')
    assert not isinstance(ctx.value, ModelOutputExhausted)
    assert len(sent) == 1 and 'output_config' not in sent[0]


def test_the_real_ledger_authorizes_the_retry_and_records_the_effort_that_was_sent():
    gw, sent = routed([THINK, DONE])
    assert gw.complete_json(system='s', user='u', call_id='c1', task='architecture') == {'a': 1}
    assert [b.get('output_config', {}).get('effort') for b in sent] == [None, 'low']
    first, retry = gw.recorder.records
    assert 'continuation #1' in retry.selection_reason and 'effort=low (retry of an answer that was all thinking)' in retry.selection_reason
    assert 'effort=' not in first.selection_reason
    assert gw.state.external_calls == 2 and gw.state.continuation_calls == 1
    assert retry.metered_cost_usd > 0


def test_the_real_ledger_refuses_the_retry_when_the_budget_has_no_room_and_nothing_extra_is_sent():
    gw, sent = routed([THINK, DONE], budget='0.05')       # one call at the model maximum is about $0.04
    with pytest.raises(Exception) as ctx:
        gw.complete_json(system='s', user='u', call_id='c2', task='architecture')
    assert len(sent) == 1                                  # no request beyond the budget
    assert 'continuation 1 refused: external model budget exceeded' in str(ctx.value)   # a stop, named as a budget stop
    assert gw.state.continuation_calls == 0 and gw.state.external_spend_usd <= Decimal('0.05')
