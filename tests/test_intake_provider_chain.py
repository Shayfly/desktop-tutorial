"""The customer conversation does not depend on Venice (owner decision 2026-12-07).

Incident: on 2026-12-07 Venice answered 402 "insufficient credit" and the customer read "the agent is unavailable",
because OMNI_INTAKE_PROVIDER=venice made Venice the ONLY provider of the intake model call. Now the same setting runs the
chain direct Claude (CONVERSATION_STATION) -> Venice -> OpenAI (catalog), and falls over only when a provider could not
serve the call.

Real path: the real budget.quote (the agent's Venice-shaped quote), the real build_gateway, the real RoutedModelGateway
and VeniceIntakeGateway, the real reservation worker and meter. The only double is the network: `urllib.request.urlopen`
answers per host like the providers do (a 402 body, a 500, a timeout, a JSON answer). No double sits at the provider seam.
"""
from __future__ import annotations

import io
import json
import logging
import os
import sys
import unittest
import urllib.error
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod.intake import budget as B
from omni_prod.intake import conversation_agent as agent
from omni_prod.intake import provider_chain as PC
from omni_prod.intake import reservation_worker as W
from omni_prod.providers import venice_gateway as VG

sys.path.insert(0, os.path.dirname(__file__))
from test_venice_in_conversation import ANSWER, OPEN                      # noqa: E402

CATALOG = (Path(__file__).resolve().parents[1] / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
SECRET = 'sk-test-SECRET-1234567890abcdef'
ENV = {**OPEN, 'OMNI_MODEL_CATALOG_JSON': CATALOG, 'ANTHROPIC_API_KEY': SECRET, 'OPENAI_API_KEY': SECRET,
       'GEMINI_API_KEY': SECRET, 'VENICE_API_KEY1': SECRET, 'OMNI_INTAKE_PROVIDER': 'venice',
       'OMNI_VENICE_PRICE_CEILING_USD_PER_M': '2.00,10.00'}
TEXT = json.dumps(ANSWER, ensure_ascii=False)
VENICE_MODELS = {'data': [{'id': m, 'model_spec': {'privacy': 'anonymized', 'pricing': {'input': {'usd': i}, 'output': {'usd': o}}}}
                          for m, i, o in (('claude-sonnet-5-5', 2, 10), ('openai-gpt-6-luna', 0.1, 0.5))]}


class _Resp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()
        self.status, self.headers = 200, {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._raw


def _http(url, code, message='refused'):
    return urllib.error.HTTPError(url, code, message, {}, io.BytesIO(json.dumps({'error': {'message': message}}).encode()))


class Network:
    """`urllib.request.urlopen` as the three providers answer it. `plan` maps a host to one of: 'ok', ('http', code[, text]),
    'timeout', ('text', answer text). Every request is kept: (host, path, method)."""

    def __init__(self, **plan):
        self.plan = {'api.anthropic.com': 'ok', 'api.venice.ai': 'ok', 'api.openai.com': 'ok', **plan}
        self.requests = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        host = url.split('/')[2]
        self.requests.append((host, url.split(host, 1)[1], req.get_method()))
        what = self.plan[host]
        if what == 'timeout':
            raise TimeoutError('timed out')
        if isinstance(what, tuple) and what[0] == 'http':
            if host == 'api.venice.ai' and req.get_method() == 'GET':
                return _Resp(VENICE_MODELS)
            raise _http(url, what[1], *(what[2:3] or ()))
        text = what[1] if isinstance(what, tuple) else TEXT
        if host == 'api.venice.ai':
            if req.get_method() == 'GET':
                return _Resp(VENICE_MODELS)
            return _Resp({'choices': [{'message': {'content': text}}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 120},
                          'cost': {'usd': '0.004'}})
        if host == 'api.anthropic.com':
            return _Resp({'content': [{'type': 'text', 'text': text}], 'stop_reason': 'end_turn', 'model': 'claude-sonnet-5-5',
                          'usage': {'input_tokens': 900, 'output_tokens': 120}})
        return _Resp({'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}], 'model': 'gpt-6.1-sol',
                      'usage': {'prompt_tokens': 900, 'completion_tokens': 120}})

    def hosts(self, method=None):
        return [h for h, _, m in self.requests if method is None or m == method]

    @property
    def posts(self):
        return self.hosts('POST')


def quote():
    with mock.patch.dict(os.environ, ENV):
        return B.quote(system='S', user='אתר לחנות פרחים', max_tokens=2400, venice_profile=agent.venice_profile())


def run(net, *, q=None, quoted=None):
    """One conversation call through build_gateway (what the worker does), then complete_json with the reservation's own id."""
    q = q or quote()
    with mock.patch.dict(os.environ, ENV), mock.patch('urllib.request.urlopen', net):
        g = W.build_gateway(quoted if quoted is not None else q.amount_usd, tuple(q.envelope['allowed_models']),
                            quote=q.envelope)
        mark = W.ledger_mark(g)
        out = g.complete_json(system='S', user='אתר לחנות פרחים', max_tokens=2400, task='conversation', call_id='c1')
        return g, out, W.meter(g, {'max_tokens': 2400}, call_id='c1', before=mark)


class TheOrderIsDirectVeniceOpenAI(unittest.TestCase):
    def test_a_venice_quote_builds_the_chain_with_venice_as_the_second_leg_not_the_only_one(self):
        q = quote()
        self.assertEqual(q.envelope['provider'], 'venice')              # OMNI_INTAKE_PROVIDER=venice stays set on the worker host
        with mock.patch.dict(os.environ, ENV):
            g = W.build_gateway(q.amount_usd, (), quote=q.envelope)
        self.assertIsInstance(g, PC.IntakeProviderChain)
        self.assertEqual([n for n, _ in g.legs], ['direct', 'venice', 'openai', 'openai-luna'])

    def test_direct_claude_answers_first_and_venice_is_never_contacted(self):
        net = Network()
        g, out, m = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com'])
        self.assertEqual(g.fallovers, [])
        self.assertEqual(m['provider'], 'anthropic-claude-sonnet-5-5')
        self.assertEqual(m['model'], 'claude-sonnet-5-5')
        self.assertNotEqual(m['cost_state'], B.COST_UNKNOWN)

    def test_the_incident_venice_402_no_longer_ends_the_turn(self):
        """2026-12-07: Venice answered 402 and the turn failed. It must be the backup: Claude answers, Venice is not asked."""
        net = Network(**{'api.venice.ai': ('http', 402)})
        _, out, _ = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertNotIn('api.venice.ai', net.posts)

    def test_venice_answers_when_direct_has_no_credit_and_the_fallover_is_logged_loudly(self):
        net = Network(**{'api.anthropic.com': ('http', 402, 'Your credit balance is too low')})
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs:
            g, out, m = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])
        self.assertEqual([(f['leg'], f['reason'], f['next']) for f in g.fallovers], [('direct', 'credit', 'venice')])
        line = [l for l in logs.output if 'INTAKE_PROVIDER_FALLOVER' in l]
        self.assertEqual(len(line), 1)
        self.assertIn('provider=direct', line[0])
        self.assertIn('reason=credit', line[0])
        self.assertIn('next=venice', line[0])
        self.assertEqual(m['provider'], 'venice')

    def test_openai_answers_last(self):
        net = Network(**{'api.anthropic.com': ('http', 500), 'api.venice.ai': ('http', 402)})
        g, out, _ = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai', 'api.openai.com'])
        self.assertEqual([(f['leg'], f['reason']) for f in g.fallovers], [('direct', 'unavailable'), ('venice', 'credit')])

    def test_a_timeout_falls_over_too(self):
        net = Network(**{'api.anthropic.com': 'timeout'})
        g, out, _ = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual((g.fallovers[0]['leg'], g.fallovers[0]['reason']), ('direct', 'timeout'))
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])

    def test_a_rejected_key_falls_over(self):
        net = Network(**{'api.anthropic.com': ('http', 401)})
        g, _, _ = run(net)
        self.assertEqual(g.fallovers[0]['reason'], 'auth')

    def test_every_provider_failing_raises_one_error_that_names_reasons_never_text(self):
        net = Network(**{'api.anthropic.com': ('http', 402), 'api.venice.ai': ('http', 402), 'api.openai.com': ('http', 503)})
        # both OpenAI legs (gpt-6.1-sol, then gpt-6-luna) are asked, and both fail
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs, \
                self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
            run(net)
        self.assertEqual(str(ctx.exception), 'every intake provider failed: direct=credit, venice=credit, openai=unavailable, '
                                      'openai-luna=unavailable')
        self.assertTrue(any('INTAKE_PROVIDERS_EXHAUSTED' in l for l in logs.output))
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai', 'api.openai.com', 'api.openai.com'])


class OurOwnErrorsDoNotFallOver(unittest.TestCase):
    def test_an_answer_that_is_not_json_is_ours_to_reject_and_no_second_provider_is_paid(self):
        net = Network(**{'api.anthropic.com': ('text', 'sorry, here is a poem')})
        with self.assertRaises(Exception) as ctx:
            run(net)
        self.assertNotIsInstance(ctx.exception, PC.IntakeProvidersExhausted)
        self.assertEqual(net.posts, ['api.anthropic.com'])

    def test_a_request_the_provider_rejects_as_malformed_is_not_a_provider_outage(self):
        net = Network(**{'api.anthropic.com': ('http', 400, 'messages: text content blocks must be non-empty')})
        with self.assertRaises(Exception):
            run(net)
        self.assertEqual(net.posts, ['api.anthropic.com'])

    def test_a_quote_that_cannot_cover_any_leg_contacts_nobody_and_raises_no_cap(self):
        net = Network()
        with self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
            run(net, quoted=Decimal('0.000001'))
        self.assertEqual(net.posts, [])
        self.assertIn('direct=over_quote', str(ctx.exception))

    def test_classification_table(self):
        from omni_prod.model_gateway import ModelHTTPError, ModelJSONRejected
        from omni_prod.model_policy import ModelPolicyViolation, SPEND_DISABLED
        from omni_prod.providers import venice as V
        for exc, want in ((V.VeniceInsufficientCredit('x'), 'credit'), (V.VeniceAuthError('x'), 'auth'),
                          (V.VeniceUnavailable('x'), 'unavailable'), (V.NoAllowedModel('x'), 'no_model'),
                          (V.VeniceBudgetExceeded('x'), 'over_quote'),
                          (ModelHTTPError('x', status=529), 'unavailable'), (ModelHTTPError('x', status=402), 'credit'),
                          (ModelHTTPError('credit balance is too low', status=400), 'credit'),
                          (ModelHTTPError('bad', status=400), None), (ModelHTTPError('bad', status=422), None),
                          (VG.VeniceOutputInvalid('x'), None), (VG.VeniceOutputTruncated('x'), None),
                          (ModelJSONRejected('x', raw='', diagnostic={}), None),
                          (ModelPolicyViolation(SPEND_DISABLED), None), (ValueError('a bug'), None)):
            with self.subTest(exc=repr(exc)):
                self.assertEqual(PC.classify(exc), want)


class TheProviderSettingIsStrict(unittest.TestCase):
    def test_unknown_value_raises_everywhere_it_is_read(self):
        with mock.patch.dict(os.environ, {'OMNI_INTAKE_PROVIDER': 'venise'}):
            with self.assertRaises(ValueError):
                VG.provider_mode()
            with self.assertRaises(ValueError):
                B.quote(system='S', user='U', max_tokens=500)

    def test_known_values(self):
        for raw, want in (('', 'routed'), ('routed', 'routed'), (' Venice ', 'venice')):
            self.assertEqual(VG.provider_mode({'OMNI_INTAKE_PROVIDER': raw}), want)


class TheLedgerOfTheChainIsOne(unittest.TestCase):
    def test_a_failed_leg_that_may_have_been_billed_keeps_the_call_unknown_never_zero(self):
        # direct accepted the prompt and then 503'd: Venice answered. Both legs are in the ledger the meter reads.
        net = Network(**{'api.anthropic.com': ('http', 503)})
        g, _, m = run(net)
        ids = {getattr(r, 'call_id', None) for r in g.recorder.records}
        self.assertEqual(ids, {'c1'})
        self.assertGreaterEqual(len(g.recorder.records), 2)
        self.assertEqual(m['attempts'], len(g.recorder.records))


class OneKeyHostIsNotWrapped(unittest.TestCase):
    def test_a_host_with_only_the_venice_key_runs_the_venice_gateway_itself(self):
        q = quote()
        env = {k: v for k, v in ENV.items() if k not in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY')}
        with mock.patch.dict(os.environ, env, clear=True), self.assertLogs('omni_prod.intake.provider_chain', level='ERROR'):
            g = W.build_gateway(q.amount_usd, (), quote=q.envelope)
        self.assertIsInstance(g, VG.VeniceIntakeGateway)


class NoSecretInTheLogs(unittest.TestCase):
    def test_a_fallover_logs_the_provider_and_the_class_never_a_key(self):
        net = Network(**{'api.anthropic.com': ('http', 402, f'bad key {SECRET}')})
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs:
            run(net)
        self.assertNotIn(SECRET, '\n'.join(logs.output))


class TheWorkerPathEndToEnd(unittest.TestCase):
    """execute_reservation on the chain: a settled answer after a fallover, and the existing failure path when all fail."""

    class Svc:
        def __init__(self, q):
            self.q, self.settled, self.released = q, None, None

        def claim(self, rid, **kw):
            return SimpleNamespace(id=rid, quote=self.q.envelope, quoted_usd=self.q.amount_usd)

        def payload(self, rid):
            return {'system': 'S', 'user': 'אתר לחנות פרחים', 'max_tokens': 2400, 'task': 'conversation'}

        def release(self, rid, reason):
            self.released = reason

        def mark_executing(self, r, **kw):
            return True

        def settle(self, r, **kw):
            self.settled = kw
            return SimpleNamespace(state='SETTLED', cost_state=kw.get('cost_state'), actual_usd=kw.get('actual_usd'),
                                   model=kw.get('model'))

    def execute(self, net):
        q = quote()
        svc = self.Svc(q)
        with mock.patch.dict(os.environ, ENV), mock.patch('urllib.request.urlopen', net), \
                mock.patch.object(B, 'ReservationService', lambda pool: svc):
            return W.execute_reservation(object(), 'res_1', worker_id='w'), svc

    def test_venice_402_the_customer_still_gets_an_answer(self):
        res, svc = self.execute(Network(**{'api.venice.ai': ('http', 402), 'api.anthropic.com': ('http', 402)}))
        self.assertTrue(res['ok'], res)
        self.assertEqual(svc.settled['result']['raw']['reply'], ANSWER['reply'])
        self.assertEqual(svc.settled['provider'], 'openai-gpt-6-1-sol')

    def test_all_failing_is_the_ordinary_failed_turn(self):
        res, svc = self.execute(Network(**{h: ('http', 402) for h in ('api.venice.ai', 'api.anthropic.com', 'api.openai.com')}))
        self.assertFalse(res['ok'])
        self.assertIn('IntakeProvidersExhausted', svc.settled['result']['error'])
        self.assertIsNone(svc.settled['result']['raw'])


if __name__ == '__main__':
    unittest.main()
