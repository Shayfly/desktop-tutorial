"""A2 1.1 live search (Gemini grounding), the parts that need no database: the flag, the quote from the price table,
the request and the parsing of a grounded answer. The money path (reserve before the call, the caps, the cache) runs on
real PostgreSQL in tests/test_a2_live_search_pg.py."""
import socket
import threading
import time
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from omni_prod.a2 import search as S
from omni_prod.intelligence import prices as P

DESCRIPTION = 'האטליז של סבא שמעון ברחובות, טלפון 0504000162'


def grounded_payload(urls, sources, *, text_extra='', queries=2, usage=True):
    out = {'candidates': [{'content': {'parts': [{'text': '\n'.join(urls) + text_extra}]},
                           'groundingMetadata': {
                               'webSearchQueries': [f'q{i}' for i in range(queries)],
                               'groundingChunks': [{'web': {'uri': f'https://vertexaisearch.cloud.google.com/'
                                                                   f'grounding-api-redirect/{i}', 'title': d}}
                                                   for i, d in enumerate(sources)]}}]}
    if usage:
        out['usageMetadata'] = {'promptTokenCount': 1200, 'toolUsePromptTokenCount': 3000,
                                'candidatesTokenCount': 400, 'thoughtsTokenCount': 100}
    return out


class Flag(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(S.live_mode({}), 'off')
        self.assertEqual(S.live_mode({'OMNI_A2_LIVE': ''}), 'off')
        self.assertEqual(S.live_mode({'OMNI_A2_LIVE': 'off'}), 'off')

    def test_on_only_when_said(self):
        self.assertEqual(S.live_mode({'OMNI_A2_LIVE': 'on'}), 'on')

    def test_an_unknown_value_raises(self):
        for value in ('yes', '1', 'true', 'onn'):
            with self.assertRaises(ValueError):
                S.live_mode({'OMNI_A2_LIVE': value})

    def test_off_never_reaches_the_ledger_or_the_network(self):
        sent = []
        with self.assertRaises(S.LiveSearchNotEnabled):
            S.live(vertical='butcher', category='retail', audience='public', style='warm', env={},
                   reservations=object(), transport=lambda *a: sent.append(a))
        self.assertEqual(sent, [])


class Quote(unittest.TestCase):
    def test_the_quote_is_the_worst_case_of_one_grounded_call(self):
        prompt = S.prompt_for(1, vertical='butcher', category='retail', city='Rehovot')
        q = S.quote_call(prompt, model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        tokens_in = len(prompt.encode()) + 64 + S.TOOL_INPUT_TOKENS_BOUND
        expected = (Decimal(tokens_in) * Decimal('0.30') + Decimal(S.MAX_OUTPUT_TOKENS) * Decimal('2.50')) / 10 ** 6 \
            + S.MAX_SEARCH_QUERIES_PER_CALL * Decimal('0.014')
        self.assertEqual(q.amount_usd, expected.quantize(Decimal('0.00000001'), rounding='ROUND_CEILING'))
        self.assertLess(3 * q.amount_usd, S.RUN_CAP_USD)          # a whole run fits the run cap
        self.assertEqual(q.envelope['task'], 'a2_grounding')

    def test_an_unknown_model_price_means_no_call(self):
        with self.assertRaises(S.LiveSearchRefused) as caught:
            S.quote_call('x', model='gemini-not-in-the-price-table', cache_key='k', tier=1, when=date(2026, 12, 4))
        self.assertEqual(caught.exception.code, 'price_unknown')

    def test_an_unknown_grounding_fee_means_no_call(self):
        without = tuple(r for r in P.SCHEDULE if r.model != S.GROUNDING_PRICE)
        with mock.patch.object(P, 'SCHEDULE', without), \
                mock.patch.object(P.price_at, '__defaults__', (None, without)):
            with self.assertRaises(S.LiveSearchRefused) as caught:
                S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        self.assertEqual(caught.exception.code, 'price_unknown')

    def test_the_grounding_fee_is_a_source_backed_row(self):
        row = P.price_at(S.GROUNDING_PRICE, date(2026, 12, 4))
        self.assertEqual(row.per_request, Decimal('0.014'))
        self.assertTrue(row.source_url.startswith('https://'))
        self.assertEqual(P.validate(), [])


class Request(unittest.TestCase):
    def test_the_request_asks_for_google_search_and_carries_no_customer_words(self):
        for tier in S.TIERS:
            body = S.request_body(S.prompt_for(tier, vertical='butcher', category='retail', city='Rehovot'))
            self.assertEqual(body['tools'], [{'google_search': {}}])
            self.assertEqual(body['generationConfig']['maxOutputTokens'], S.MAX_OUTPUT_TOKENS)
            self.assertNotIn('שמעון', str(body))
            self.assertNotIn('0504000162', str(body))

    def test_the_three_tiers_ask_three_different_things(self):
        texts = [S.prompt_for(t, vertical='butcher', category='retail', city=None) for t in S.TIERS]
        self.assertIn('Israel', texts[0])
        self.assertIn('butcher', texts[1])
        self.assertIn('retail', texts[2])
        self.assertNotIn('butcher', texts[2])


class Parse(unittest.TestCase):
    def test_only_urls_of_grounding_sources_are_candidates(self):
        payload = grounded_payload(['https://www.shimon-meat.co.il/', 'https://made-up-memory.example/',
                                    'https://shop.carnes.es/home', 'https://vertexaisearch.cloud.google.com/x'],
                                   ['shimon-meat.co.il', 'carnes.es'])
        got = S.parse_grounded(payload)
        self.assertEqual(got['urls'], ['https://www.shimon-meat.co.il/', 'https://shop.carnes.es/home'])
        self.assertEqual(got['dropped_ungrounded'], 2)
        self.assertEqual(got['search_queries'], 2)

    def test_at_most_twenty_per_tier_and_the_rest_is_counted(self):
        urls = [f'https://site{i}.example.com/' for i in range(25)]
        got = S.parse_grounded(grounded_payload(urls, ['example.com']))
        self.assertEqual((len(got['urls']), got['cut']), (20, 5))

    def test_the_cost_is_tokens_and_queries_at_the_quoted_prices(self):
        q = S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        usage = grounded_payload([], [])['usageMetadata']
        cost = S.actual_cost(usage, 2, q.envelope)
        self.assertEqual(cost, (Decimal(4200) * Decimal('0.30') + Decimal(500) * Decimal('2.50')) / 10 ** 6
                         + 2 * Decimal('0.014'))

    def test_no_usage_reported_is_an_unknown_cost_never_zero(self):
        q = S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        self.assertIsNone(S.actual_cost({}, 2, q.envelope))

    def test_a_malformed_token_count_is_refused_never_priced(self):
        q = S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        good = {'promptTokenCount': 10, 'candidatesTokenCount': 10}
        for field in ('promptTokenCount', 'candidatesTokenCount', 'toolUsePromptTokenCount', 'thoughtsTokenCount'):
            for bad in (-1, -10 ** 9, True, False, 1.5, 3.0, '7', [1]):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    S.actual_cost({**good, field: bad}, 1, q.envelope)
        self.assertEqual(S.actual_cost({**good, 'toolUsePromptTokenCount': 0, 'thoughtsTokenCount': 0}, 0, q.envelope),
                         S.actual_cost(good, 0, q.envelope))

    def test_internal_hosts_are_never_candidates_even_when_named_as_a_source(self):
        bad = ['https://10.0.0.5/admin', 'https://169.254.169.254/latest/', 'https://127.0.0.1/', 'https://192.168.1.2/',
               'https://localhost/x', 'https://100.64.0.1/']
        sources = ['10.0.0.5', '169.254.169.254', '127.0.0.1', '192.168.1.2', 'localhost', 'good.example.com']
        got = S.parse_grounded(grounded_payload(bad + ['https://good.example.com/'], sources))
        self.assertEqual(got['urls'], ['https://good.example.com/'])
        self.assertEqual(got['dropped_ungrounded'], len(bad))

    def test_a_public_ip_literal_is_not_rejected_by_the_host_check(self):
        self.assertTrue(S._public_host('93.184.216.34'))
        self.assertFalse(S._public_host('10.0.0.5'))

    def test_every_spelling_of_an_internal_address_is_refused(self):
        for host in ('127.1', '127.0.1', '0177.0.0.1', '0x7f.1', '2130706433', '0x7f000001', '017700000001', '0',
                     '10.1', '167772161', '169.254.169.254', '0xa9fea9fe', '192.168.1', '08.1', '0x', '1.2.3.4.5',
                     '::1', '[::1]', '::', '::ffff:127.0.0.1', '[::ffff:7f00:1]', 'fe80::1', 'fd00::1',
                     '127.0.0.1.nip.io', 'a.b.sslip.io', 'x.xip.io', 'foo.localtest.me', 'sslip.io', 'LOCALHOST.',
                     'a.localhost', ''):
            with self.subTest(host=host):
                self.assertFalse(S._public_host(host))

    def test_public_names_and_addresses_stay_public(self):
        for host in ('example.com', 'shop.co.il', 'www.xn--4dbcb.il', '93.184.216.34', '1.1.1.1', '2001:4860:4860::8888',
                     'nip.io.example.com', 'notnip.io.example.org'):
            with self.subTest(host=host):
                self.assertTrue(S._public_host(host))

    def test_an_internal_form_named_as_a_source_and_in_the_text_is_dropped(self):
        bad = ['https://127.1/', 'https://0177.0.0.1/x', 'https://2130706433/', 'https://0x7f000001/',
               'https://127.0.0.1.nip.io/', 'https://a.sslip.io/']
        got = S.parse_grounded(grounded_payload(bad + ['https://good.example.com/'],
                                                ['127.1', '0177.0.0.1', '2130706433', '0x7f000001',
                                                 '127.0.0.1.nip.io', 'a.sslip.io', 'good.example.com']))
        self.assertEqual(got['urls'], ['https://good.example.com/'])
        self.assertEqual(got['dropped_ungrounded'], len(bad))


class SlowDrip(unittest.TestCase):
    """The total deadline of http_transport on a real socket: a server that sends one byte before every socket timeout
    runs, with the per-read timeout alone, for ever (the timeout restarts on every byte)."""

    def serve(self, body: bytes, gap: float):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        self.addCleanup(srv.close)

        def run():
            try:
                c, _ = srv.accept()
                c.recv(65536)
                c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n' % len(body))
                for b in body:
                    c.sendall(bytes([b]))
                    time.sleep(gap)
                time.sleep(0.2)                          # let the client's request body drain: no reset
                c.close()
            except OSError:
                pass                                     # the client gave up: that is what the test wants
        threading.Thread(target=run, daemon=True).start()
        return srv.getsockname()[1]

    def transport(self, port, *, timeout, deadline):
        with mock.patch.object(S, 'GENERATE_URL', f'http://127.0.0.1:{port}/{{model}}'), \
                mock.patch.object(S, 'TIMEOUT_SECONDS', timeout), mock.patch.object(S, 'TOTAL_DEADLINE_SECONDS', deadline), \
                mock.patch.dict('os.environ', {'NO_PROXY': '*', 'no_proxy': '*'}):
            started = time.monotonic()
            try:
                return S.http_transport('m', {}, 'k'), time.monotonic() - started
            except Exception as exc:                     # noqa: BLE001 - the type is asserted by the caller
                return exc, time.monotonic() - started

    def test_the_total_deadline_is_inside_the_lease_and_not_below_the_read_timeout(self):
        self.assertLess(S.TOTAL_DEADLINE_SECONDS, S.LEASE_SECONDS)
        self.assertGreaterEqual(S.TOTAL_DEADLINE_SECONDS, S.TIMEOUT_SECONDS)

    def test_a_server_that_drips_a_byte_per_timeout_is_cut_at_the_total_deadline(self):
        port = self.serve(b'{"candidates": []}' + b' ' * 40, gap=0.3)          # ~17 s of dripping, 1 s timeout
        out, wall = self.transport(port, timeout=1, deadline=1.5)
        self.assertIsInstance(out, TimeoutError)
        self.assertLessEqual(wall, 1.5 + 0.6, f'the call ran {wall:.2f}s past a 1.5s deadline')

    def test_the_last_read_waits_only_for_what_is_left_of_the_deadline(self):
        # a server that sends the headers and then goes silent: the read timeout is 30 s, the deadline 1 s
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        self.addCleanup(srv.close)

        def run():
            c, _ = srv.accept()
            c.recv(65536)
            c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{')
            time.sleep(5)
            c.close()
        threading.Thread(target=run, daemon=True).start()
        out, wall = self.transport(srv.getsockname()[1], timeout=30, deadline=1)
        self.assertIsInstance(out, TimeoutError)
        self.assertLessEqual(wall, 1 + 0.6)

    def test_a_prompt_answer_still_returns(self):
        port = self.serve(b'{"candidates": []}', gap=0)
        out, wall = self.transport(port, timeout=5, deadline=5)
        self.assertEqual(out, {'candidates': []})


class OwnerCostReport(unittest.TestCase):
    def test_an_a2_grounding_reservation_is_its_own_action_not_a_conversation_turn(self):
        from omni_prod import owner_costs
        row = ('irs_1', 'a2-live', 'run-x', 'SETTLED', 'ESTIMATED', Decimal('0.1'), 'a2_grounding', None)
        self.assertEqual(owner_costs._intake_action(row)['action'], 'a2_grounding')
        row = row[:6] + ('conversation_turn',) + row[7:]
        self.assertEqual(owner_costs._intake_action(row)['action'], 'conversation_turn')


if __name__ == '__main__':
    unittest.main()
