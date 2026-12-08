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
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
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
        self.timeouts = []          # (host, the socket timeout the caller passed) of every completion request
        self.delay = {}             # host -> seconds a refusal takes to come back (real time)

    def __call__(self, req, timeout=None):
        url = req.full_url
        host = url.split('/')[2]
        self.requests.append((host, url.split(host, 1)[1], req.get_method()))
        what = self.plan[host]
        if req.get_method() == 'POST':
            self.timeouts.append((host, timeout))
        if what == 'timeout':
            raise TimeoutError('timed out')
        if what == 'hang':             # a provider that never answers: the socket timeout is what ends it, in real time
            time.sleep(min(timeout, 8.0))      # (a test never waits a provider's own 300 s)
            raise TimeoutError('timed out')
        if req.get_method() == 'POST' and self.delay.get(host):
            time.sleep(self.delay[host])
        if what == 'empty':            # HTTP 200, no text: the provider answered and was paid
            return _Resp({'content': [{'type': 'text', 'text': ''}], 'stop_reason': 'end_turn', 'model': 'claude-sonnet-5-5',
                          'usage': {'input_tokens': 900, 'output_tokens': 2400}})
        if what == 'shape':            # HTTP 200, a body of the wrong shape
            return _Resp({'id': 'x'})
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
        self.assertEqual(m['cost_state'], B.CONFIRMED)                  # the 402 of the direct leg is no spend, not UNKNOWN

    def test_openai_answers_last(self):
        net = Network(**{'api.anthropic.com': ('http', 402), 'api.venice.ai': ('http', 402)})
        g, out, m = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai', 'api.openai.com'])
        self.assertEqual([(f['leg'], f['reason']) for f in g.fallovers], [('direct', 'credit'), ('venice', 'credit')])
        self.assertEqual(m['provider'], 'openai-gpt-6-1-sol')

    def test_a_5xx_may_have_been_billed_so_the_next_leg_needs_room_in_the_quote(self):
        # the quote pays for ONE worst-case call. Direct answered 503 after the request was sent: it may have been billed, so a
        # second worst-case call would exceed the quote. Skipped with a log line, never contacted.
        net = Network(**{'api.anthropic.com': ('http', 503)})
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs, \
                self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
            run(net)
        self.assertEqual(net.posts, ['api.anthropic.com'])
        self.assertIn('venice=over_quote', str(ctx.exception))
        self.assertTrue(any('INTAKE_PROVIDER_LEG_SKIPPED' in l and 'provider=venice' in l and 'reason=over_quote' in l
                            for l in logs.output))

    def test_with_room_in_the_quote_a_5xx_falls_over_and_the_call_stays_unknown(self):
        q = quote()
        net = Network(**{'api.anthropic.com': ('http', 503)})
        g, out, m = run(net, q=q, quoted=q.amount_usd * 2)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])
        self.assertEqual(m['cost_state'], B.COST_UNKNOWN)          # the 503 may have been billed: held, never $0

    def test_total_spend_is_bounded_by_the_quote_across_legs(self):
        q = quote()
        net = Network(**{'api.anthropic.com': ('http', 503), 'api.venice.ai': ('http', 503)})
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR'), self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
            run(net, q=q, quoted=q.amount_usd * 2)       # room for two worst cases, not for a third
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])
        self.assertIn('openai=over_quote, openai-luna=over_quote', str(ctx.exception))

    def test_a_rejected_key_falls_over(self):
        net = Network(**{'api.anthropic.com': ('http', 401)})
        g, _, _ = run(net)
        self.assertEqual(g.fallovers[0]['reason'], 'auth')

    def test_every_provider_failing_raises_one_error_that_names_reasons_never_text(self):
        net = Network(**{'api.anthropic.com': ('http', 402), 'api.venice.ai': ('http', 402), 'api.openai.com': ('http', 402)})
        # both OpenAI legs (gpt-6.1-sol, then gpt-6-luna) are asked, and both are refused
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs, \
                self.assertRaises(PC.IntakeProvidersExhausted) as ctx:
            run(net)
        self.assertEqual(str(ctx.exception), 'every intake provider failed: direct=credit, venice=credit, openai=credit, '
                                      'openai-luna=credit')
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

    def test_the_decision_reads_the_transports_status_never_the_body_text(self):
        from omni_prod.model_gateway import ModelGatewayError, ModelHTTPError, ModelJSONRejected, ProviderQuotaUnavailable
        from omni_prod.model_policy import ModelPolicyViolation, SPEND_DISABLED
        from omni_prod.providers import venice as V

        def obs(statuses=(), failures=()):
            o = PC.Observation(PC.Deadline(60))
            o.statuses, o.failures, o.sent = list(statuses), list(failures), bool(statuses or failures)
            return o
        wrapped = lambda text: ModelGatewayError('all model routes failed: ' + text)           # noqa: E731
        table = (
            # (exception, statuses the transport saw, failures) -> (reason, may be billed)
            (wrapped('x'), [402], (), ('credit', False)), (wrapped('x'), [401], (), ('auth', False)),
            (wrapped('x'), [403], (), ('auth', False)), (wrapped('x'), [429], (), ('unavailable', False)),
            # Anthropic's empty-balance 400 is the routed gateway's own signal; a body that merely says so is not read
            (ModelGatewayError('credit balance is too low'), [400], (), (None, True)),
            (ProviderQuotaUnavailable({'anthropic-claude-sonnet-5-5'}), [400], (), ('credit', False)),
            (wrapped('x'), [500], (), ('unavailable', True)), (wrapped('x'), [529], (), ('unavailable', True)),
            (wrapped('x'), [], ['timeout'], ('timeout', True)),
            # a 400 whose body talks about another status is still a 400: ours
            (wrapped('HTTP 400: prompt too long, see HTTP 429 section'), [400], (), (None, True)),
            (wrapped('x'), [422], (), (None, True)),
            # a continuation after a 200 that then fails is still an answer we paid for
            (wrapped('x'), [200, 503], (), (None, True)),
            # a 2xx answer arrived: whatever is wrong with it, it is ours (empty, shape, content filter, stream error, refusal)
            (wrapped('empty model response (finish_reason=content_filter)'), [200], (), (None, True)),
            (wrapped('invalid model response shape'), [200], (), (None, True)),
            (wrapped('model stream error: overloaded_error'), [200], (), (None, True)),
            (ModelHTTPError('x', status=503, served=True), [200], (), (None, True)),
            (VG.VeniceOutputInvalid('x'), [200], (), (None, True)), (ModelJSONRejected('x', raw='', diagnostic={}), [200], (), (None, True)),
            # never contacted
            (V.NoAllowedModel('x'), [], (), ('no_model', False)), (V.VeniceBudgetExceeded('x'), [], (), ('over_quote', False)),
            (V.VeniceKeyMissing('x'), [], (), ('auth', False)),
            (wrapped('no eligible model route for this request'), [], (), ('no_route', False)),
            (ModelPolicyViolation(SPEND_DISABLED), [], (), (None, True)), (ValueError('a bug'), [], (), (None, True)),
        )
        for exc, statuses, failures, want in table:
            with self.subTest(exc=repr(exc)[:70], statuses=statuses, failures=failures):
                self.assertEqual(PC.decide(exc, obs(statuses, failures)), want)

    def test_an_empty_answer_after_a_200_is_raised_not_retried_on_another_provider(self):
        for plan in ('empty', 'shape'):
            with self.subTest(plan=plan):
                net = Network(**{'api.anthropic.com': plan})
                with self.assertRaises(Exception) as ctx:
                    run(net)
                self.assertNotIsInstance(ctx.exception, PC.IntakeProvidersExhausted)
                self.assertEqual(net.posts, ['api.anthropic.com'])

    def test_a_400_whose_body_mentions_a_429_is_not_an_outage(self):
        net = Network(**{'api.anthropic.com': ('http', 400, 'prompt too long, see HTTP 429 section')})
        with self.assertRaises(Exception) as ctx:
            run(net)
        self.assertNotIsInstance(ctx.exception, PC.IntakeProvidersExhausted)
        self.assertEqual(net.posts, ['api.anthropic.com'])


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
    def test_a_leg_that_may_have_been_billed_keeps_the_call_unknown_never_zero(self):
        q = quote()
        net = Network(**{'api.anthropic.com': ('http', 503)})
        g, _, m = run(net, q=q, quoted=q.amount_usd * 2)
        self.assertEqual({getattr(r, 'call_id', None) for r in g.recorder.records}, {'c1'})
        self.assertGreaterEqual(len(g.recorder.records), 2)
        self.assertEqual((m['attempts'], m['cost_state']), (len(g.recorder.records), B.COST_UNKNOWN))

    def test_a_refusal_that_was_not_billed_is_metered_as_no_spend(self):
        # B2: 402, 401, 403, 429 and Anthropic's 400 "credit balance" processed nothing; as with the Venice fix of 2026-11-19
        # they leave no record, so a conversation is not charged a turn or held at the worst case for them
        for status, text in ((402, 'refused'), (401, 'refused'), (403, 'refused'), (429, 'slow down'),
                             (400, 'Your credit balance is too low')):
            with self.subTest(status=status):
                net = Network(**{'api.anthropic.com': ('http', status, text)})
                g, out, m = run(net)
                self.assertEqual(out['reply'], ANSWER['reply'])
                self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])
                self.assertEqual(m['provider'], 'venice')
                self.assertEqual(m['attempts'], 1)                          # Venice's own; the refusal left none
                self.assertEqual(m['cost_state'], B.CONFIRMED)
                self.assertEqual(m['actual_usd'], Decimal('0.004'))

    def test_every_leg_refusing_is_zero_spend_not_unknown(self):
        net = Network(**{h: ('http', 402) for h in ('api.venice.ai', 'api.anthropic.com', 'api.openai.com')})
        q = quote()
        with mock.patch.dict(os.environ, ENV), mock.patch('urllib.request.urlopen', net):
            g = W.build_gateway(q.amount_usd, (), quote=q.envelope)
            mark = W.ledger_mark(g)
            with self.assertRaises(PC.IntakeProvidersExhausted):
                g.complete_json(system='S', user='אתר לחנות פרחים', max_tokens=2400, task='conversation', call_id='c1')
            m = W.meter(g, {'max_tokens': 2400}, call_id='c1', before=mark)
        self.assertEqual((m['contacted'], m['cost_state'], m['actual_usd']), (False, B.CONFIRMED_ZERO, Decimal('0')))


class TheChainEndsInsideTheLease(unittest.TestCase):
    """B1: the lease is 90 s and the RQ job timeout 120 s; neither is changed. The chain has one deadline and every request's
    socket timeout is clamped to what is left. Real elapsed time: a provider that hangs blocks for the timeout it is given."""
    FAST = {'CHAIN_DEADLINE_SECONDS': 3.0, 'LEG_MARGIN_SECONDS': 0.4, 'MIN_LEG_SECONDS': 0.5}

    def fast(self):
        stack = [mock.patch.object(PC, k, v) for k, v in self.FAST.items()]
        for m in stack:
            m.start()
            self.addCleanup(m.stop)

    def test_a_hung_provider_is_cut_at_the_deadline_not_at_its_own_300_seconds(self):
        self.fast()
        net = Network(**{'api.anthropic.com': 'hang'})
        t0 = time.monotonic()
        with self.assertLogs('omni_prod.intake.provider_chain', level='ERROR') as logs, self.assertRaises(PC.IntakeProvidersExhausted):
            run(net)
        elapsed = time.monotonic() - t0
        host, given = net.timeouts[0]
        self.assertEqual(host, 'api.anthropic.com')
        self.assertLessEqual(given, 3.0 - 0.4)                      # the catalog says 300 s for Sonnet
        self.assertGreater(elapsed, 2.0)                           # it really waited
        self.assertLess(elapsed, 3.0)                              # and ended inside the deadline
        self.assertEqual(net.posts, ['api.anthropic.com'])        # the rest had no time: skipped, loudly
        self.assertTrue(any('INTAKE_PROVIDER_LEG_SKIPPED' in l and 'reason=deadline' in l for l in logs.output))

    def test_a_slow_refusal_shortens_the_next_legs_timeout(self):
        self.fast()
        net = Network(**{'api.anthropic.com': ('http', 402)})
        net.delay = {'api.anthropic.com': 1.0}
        g, out, _ = run(net)
        self.assertEqual(out['reply'], ANSWER['reply'])
        self.assertEqual(net.posts, ['api.anthropic.com', 'api.venice.ai'])
        venice_timeout = dict(net.timeouts)['api.venice.ai']
        self.assertLessEqual(venice_timeout, 3.0 - 1.0 - 0.4 + 0.2)   # what was left, minus the margin (Venice's own is 60 s)

    # N1 / N2: the socket timeout is an IDLE timeout; the wall clock must end the request too ----------------------------
    @staticmethod
    def slow_server(chunks, pause):
        """A local provider that sends a valid header, then its body one chunk at a time with `pause` seconds between them."""
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)

        def serve():
            c, _ = srv.accept()
            c.recv(65536)
            try:
                c.sendall(chunks[0])
                for part in chunks[1:]:
                    time.sleep(pause)
                    c.sendall(part)
            except OSError:
                pass
            finally:
                c.close()
                srv.close()
        threading.Thread(target=serve, daemon=True).start()
        return srv.getsockname()[1]

    def test_a_body_that_trickles_in_is_cut_at_the_deadline_not_when_it_ends(self):
        self.fast()
        body = b'{"content":[{"type":"text","text":"x"}]}'                 # 38 bytes, one per 0.25 s: about 9.5 s
        port = self.slow_server([b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(body)] + [bytes([b]) for b in body], 0.25)
        obs = PC.Observation(PC.Deadline(PC.CHAIN_DEADLINE_SECONDS))
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            with obs.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/v1/messages', data=b'{}'), timeout=300) as r:
                r.read()
        elapsed = time.monotonic() - t0
        self.assertGreater(elapsed, 2.0)
        self.assertLess(elapsed, 3.0 + 0.3)                                # the deadline, not the 9.5 s the body needs

    def test_a_venice_answer_that_trickles_in_is_cut_at_the_deadline_too(self):
        self.fast()
        obs = PC.Observation(PC.Deadline(PC.CHAIN_DEADLINE_SECONDS))
        transport = obs.wrap_transport(lambda *a: (time.sleep(6), (200, {}))[1])     # an answer that takes 6 s to arrive
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            transport('POST', 'https://api.venice.ai/api/v1/chat/completions', {}, {}, 60)
        self.assertLess(time.monotonic() - t0, 3.0 + 0.3)
        self.assertEqual(obs.failures, ['timeout'])

    def test_a_stream_that_never_ends_is_cut_at_the_deadline(self):
        """N2: a catalog entry with stream true. The stream reader sets its own socket timeout (the entry's 300 s idle bound) before
        each line; the chain's wall clock still ends the request."""
        self.fast()
        event = b'event: ping\ndata: {"type": "ping"}\n\n'
        port = self.slow_server([b'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n'] + [event] * 16, 0.5)   # 8 s, no message_stop
        real = urllib.request.urlopen
        items = json.loads(CATALOG)
        for item in items:
            if item['model'] == 'claude-sonnet-5-5':
                item['stream'] = True

        def local(req, timeout=None):
            return real(urllib.request.Request(f'http://127.0.0.1:{port}/v1/messages', data=req.data), timeout=timeout)
        q = quote()
        t0 = time.monotonic()
        with mock.patch.dict(os.environ, {**ENV, 'OMNI_MODEL_CATALOG_JSON': json.dumps(items)}), \
                mock.patch('urllib.request.urlopen', local):
            g = W.build_gateway(q.amount_usd, (), quote=q.envelope)
            with self.assertRaises(Exception):
                g.complete_json(system='S', user='U', max_tokens=2400, task='conversation', call_id='c1')
        self.assertLess(time.monotonic() - t0, 3.0 + 0.5)

    def test_production_constants_sit_inside_the_lease(self):
        import inspect
        lease = inspect.signature(W.execute_reservation).parameters['lease_seconds'].default
        self.assertLess(PC.CHAIN_DEADLINE_SECONDS + PC.LEG_MARGIN_SECONDS, lease)
        self.assertLess(PC.CHAIN_DEADLINE_SECONDS, 120)             # the RQ job timeout


class OnlyNotConfiguredLegsAreLeftOut(unittest.TestCase):
    def test_a_malformed_quote_raises_as_on_main_not_a_degraded_chain(self):
        q = quote()
        bad = dict(q.envelope)
        del bad['venice_ceiling_usd_per_m']
        with mock.patch.dict(os.environ, ENV), self.assertRaises(KeyError):
            W.build_gateway(q.amount_usd, (), quote=bad)

    def test_an_invalid_catalog_raises_instead_of_leaving_the_routed_legs_out(self):
        q = quote()
        with mock.patch.dict(os.environ, {**ENV, 'OMNI_MODEL_CATALOG_JSON': '{"not": "a list"}'}):
            with self.assertRaises(Exception) as ctx:
                W.build_gateway(q.amount_usd, (), quote=q.envelope)
        self.assertNotIsInstance(ctx.exception, PC.IntakeProvidersExhausted)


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
        self.assertIn(svc.settled['cost_state'], (B.CONFIRMED, B.ESTIMATED))
        self.assertNotEqual(svc.settled['cost_state'], B.COST_UNKNOWN)       # the two refusals were not billed

    def test_all_failing_is_the_ordinary_failed_turn(self):
        res, svc = self.execute(Network(**{h: ('http', 402) for h in ('api.venice.ai', 'api.anthropic.com', 'api.openai.com')}))
        self.assertFalse(res['ok'])
        self.assertIn('IntakeProvidersExhausted', svc.settled['result']['error'])
        self.assertIsNone(svc.settled['result']['raw'])
        self.assertEqual((svc.settled['cost_state'], svc.settled['actual_usd']), (B.CONFIRMED_ZERO, Decimal('0')))   # refused: no spend


if __name__ == '__main__':
    unittest.main()
