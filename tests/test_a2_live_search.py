"""A2 1.1 live search (Gemini grounding), the parts that need no database: the flag, the quote from the price table,
the request and the parsing of a grounded answer. The money path (reserve before the call, the caps, the cache) runs on
real PostgreSQL in tests/test_a2_live_search_pg.py."""
import os
import socket
import ssl
import subprocess
import tempfile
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

    def test_the_search_fee_is_never_dropped_to_zero(self):
        q = S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        for bad in ('a b c', {'a': 1}, 3, True):
            with self.subTest(queries=bad):
                payload = grounded_payload(['https://good.example.com/'], ['good.example.com'])
                payload['candidates'][0]['groundingMetadata']['webSearchQueries'] = bad
                with self.assertRaises(ValueError):
                    S.parse_grounded(payload)
        for missing in (None, []):                      # sources named, the queries that found them not
            with self.subTest(queries=missing):
                payload = grounded_payload(['https://good.example.com/'], ['good.example.com'])
                if missing is None:
                    del payload['candidates'][0]['groundingMetadata']['webSearchQueries']
                else:
                    payload['candidates'][0]['groundingMetadata']['webSearchQueries'] = missing
                got = S.parse_grounded(payload)
                self.assertIsNone(got['search_queries'])
                self.assertIsNone(S.actual_cost(got['usage'], got['search_queries'], q.envelope))
        got = S.parse_grounded(grounded_payload(['https://good.example.com/'], ['good.example.com'], queries=3))
        self.assertEqual(got['search_queries'], 3)
        nothing = S.parse_grounded({'candidates': [{'content': {'parts': [{'text': ''}]}}],
                                    'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 1}})
        self.assertEqual(nothing['search_queries'], 0)     # no grounding at all: no search ran, no fee

    def test_a_search_fee_of_zero_needs_proof_that_no_search_ran(self):
        q = S.quote_call('x', model='gemini-3.5-flash-lite', cache_key='k', tier=1, when=date(2026, 12, 4))
        usage = {'promptTokenCount': 10, 'candidatesTokenCount': 10}

        def run(meta, usage_=usage):
            cand = {'content': {'parts': [{'text': ''}]}}
            if meta is not None:
                cand['groundingMetadata'] = meta
            got = S.parse_grounded({'candidates': [cand], 'usageMetadata': usage_})
            return got['search_queries'], S.actual_cost(got['usage'], got['search_queries'], q.envelope)
        shapes = {'searchEntryPoint only': {'searchEntryPoint': {'renderedContent': '<div/>'}},
                  'groundingSupports only': {'groundingSupports': [{'segment': {}}]},
                  'groundingChunks as a dict': {'groundingChunks': {'web': {}}},
                  'groundingChunks as 0': {'groundingChunks': 0},
                  'groundingChunks as an empty string': {'groundingChunks': ''},
                  'groundingChunks as False': {'groundingChunks': False}}
        for name, meta in shapes.items():
            with self.subTest(shape=name):
                self.assertEqual(run(meta), (None, None))
        with self.subTest(shape='tool-use tokens and no metadata'):
            self.assertEqual(run(None, {**usage, 'toolUsePromptTokenCount': 900}), (None, None))
        with self.subTest(shape='tool-use tokens and an empty metadata block'):
            self.assertEqual(run({}, {**usage, 'toolUsePromptTokenCount': 1}), (None, None))
        for name, (meta, use) in {'no metadata, no tool tokens': (None, usage),
                                  'an empty metadata block': ({}, usage),
                                  'an empty chunk list': ({'groundingChunks': []}, usage),
                                  'tool tokens 0': (None, {**usage, 'toolUsePromptTokenCount': 0})}.items():
            with self.subTest(searched_nothing=name):
                count, cost = run(meta, use)
                self.assertEqual(count, 0)
                self.assertIsNotNone(cost)                # a call that searched nothing owes no search fee

    def test_a_backslash_or_userinfo_in_the_authority_is_never_a_candidate(self):
        bad = ['https://127.0.0.1\\@good.example.com/', 'https://169.254.169.254\\@good.example.com/latest',
               'https://evil.example.org@good.example.com/', 'https://good.example.com%2f@evil.example.org/']
        got = S.parse_grounded(grounded_payload(bad + ['https://good.example.com/ok'], ['good.example.com']))
        self.assertEqual(got['urls'], ['https://good.example.com/ok'])
        self.assertFalse(any('\\' in u or '@' in u or '%' in u for u in got['urls']))

    def test_reserved_and_special_use_names_are_refused(self):
        for host in ('foo.local', 'router.lan', 'metadata.internal', 'x.home.arpa', 'a.test', 'a.invalid', 'a.example',
                     'abc.onion', 'x.localhost', 'app.vcap.me', 'a.lacolhost.com', 'x.local.gd', 'localho.st',
                     'a.fuf.me', '7f000001.c0a80001.rbndr.us'):
            with self.subTest(host=host):
                self.assertFalse(S._public_host(host))
        for host in ('localhost.localdomain', 'a.corp', 'x.home', 'a.b.intranet', 'a.private', 'a.alt', 'x.localdomain'):
            with self.subTest(host=host):
                self.assertFalse(S._public_host(host))
        for host in ('64:ff9b::7f00:1', '[64:ff9b::a00:1]', '64:ff9b::c0a8:1', '::127.0.0.1', '[::10.0.0.1]', '::0.0.0.2',
                     '::ffff:0:7f00:1', '[::ffff:0:a00:1]', '::ffff:93.184.216.34', '::ffff:0:5db8:d822'):
            with self.subTest(host=host):                # IPv4 in disguise: NAT64 to an internal address, compatible, SIIT, mapped
                self.assertFalse(S._public_host(host))
        self.assertTrue(S._public_host('64:ff9b::5db8:d822'))   # NAT64 to a public IPv4 address is a public one
        for host in ('example.com', 'good.example.org', 'testing.co.il', 'lan.example.com', 'internal.com', 'home.example.com'):
            with self.subTest(host=host):
                self.assertTrue(S._public_host(host))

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
    """The total deadline of http_transport on real sockets, in every phase and on both schemes. A server that sends a
    byte before each socket timeout is never cut by a per-read timeout (it restarts on every byte), http.client's own
    readline loops (header lines, chunk-size lines, trailers) are not bounded by it either, and create_connection gives
    every address of a name the full timeout. Each drip case: per-read timeout 1 s, total deadline 1.5 s, one byte every
    0.3 s for much longer than that. The TLS cases run through the real HTTPSConnection of urllib (Watched subclass)
    against a local server with a self-signed certificate made here."""

    OK = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n'
    CHUNKED = OK + b'Transfer-Encoding: chunked\r\n\r\n'
    HOST = 'gemini.invalid-probe'                      # resolved by a fake resolver in the connect cases

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.cert, cls.key = os.path.join(cls.tmp.name, 'cert.pem'), os.path.join(cls.tmp.name, 'key.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
                        '-keyout', cls.key, '-out', cls.cert, '-days', '2', '-subj', '/CN=127.0.0.1',
                        '-addext', 'subjectAltName=IP:127.0.0.1,DNS:localhost',
                        '-addext', 'basicConstraints=critical,CA:TRUE'], check=True, capture_output=True)

    def listener(self, addr='127.0.0.1', backlog=5):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((addr, 0))
        srv.listen(backlog)
        self.addCleanup(srv.close)
        return srv

    def blackhole(self, addr):
        """A listener whose accept queue is full: a new SYN is dropped and connect() hangs until its timeout."""
        srv = self.listener(addr, 0)
        for _ in range(3):
            c = socket.socket()
            c.setblocking(False)
            try:
                c.connect(srv.getsockname())
            except BlockingIOError:
                pass
            self.addCleanup(c.close)
        time.sleep(0.2)
        return srv.getsockname()

    def serve(self, script, *, tls=False, stall_handshake=False, addr='127.0.0.1'):
        """script: a list of (bytes, gap): each piece is sent one byte at a time with `gap` seconds between bytes."""
        srv = self.listener(addr)

        def run():
            try:
                c, _ = srv.accept()
                if stall_handshake:
                    c.recv(65536)                        # the ClientHello, never answered
                    time.sleep(10)
                    return
                if tls:
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ctx.load_cert_chain(self.cert, self.key)
                    c = ctx.wrap_socket(c, server_side=True)
                c.recv(65536)
                for data, gap in script:
                    for b in data:
                        c.sendall(bytes([b]))
                        if gap:
                            time.sleep(gap)
                time.sleep(0.2)                          # let the client's request body drain: no reset
                c.close()
            except (OSError, ValueError):
                pass                                     # the client gave up: that is what the test wants
        threading.Thread(target=run, daemon=True).start()
        return srv.getsockname()[1]

    def transport(self, url, *, timeout=1, deadline=1.5, addrs=None, v6=()):
        patches = [mock.patch.object(S, 'GENERATE_URL', url), mock.patch.object(S, 'TIMEOUT_SECONDS', timeout),
                   mock.patch.object(S, 'TOTAL_DEADLINE_SECONDS', deadline),
                   mock.patch.dict('os.environ', {'NO_PROXY': '*', 'no_proxy': '*', 'SSL_CERT_FILE': self.cert})]
        if addrs is not None:                           # a fake resolver: the name has these addresses, in this order
            real = socket.getaddrinfo

            def resolve(host, port, *a, **k):
                if host == self.HOST:
                    first = [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', (a, port, 0, 0)) for a in v6]
                    return first + [(socket.AF_INET, socket.SOCK_STREAM, 6, '', addr) for addr in addrs]
                return real(host, port, *a, **k)
            patches.append(mock.patch('socket.getaddrinfo', resolve))
        for p in patches:
            p.start()
        started = time.monotonic()
        try:
            out = S.http_transport('m', {}, 'k')
        except Exception as exc:                         # noqa: BLE001 - the type is asserted by the caller
            out = exc
        wall = time.monotonic() - started
        for p in reversed(patches):
            p.stop()
        return out, wall

    def http(self, port):
        return f'http://127.0.0.1:{port}/{{model}}'

    def https(self, port, host='127.0.0.1'):
        return f'https://{host}:{port}/{{model}}'

    def assertCut(self, url, *, timeout=1, deadline=1.5, addrs=None):
        out, wall = self.transport(url, timeout=timeout, deadline=deadline, addrs=addrs)
        self.assertIsInstance(out, TimeoutError, repr(out))
        self.assertLessEqual(wall, deadline + 0.6, f'the call ran {wall:.2f}s past a {deadline}s deadline')

    BODY = [(OK + b'Content-Length: 80\r\n\r\n', 0), (b'{"candidates": []}' + b' ' * 62, 0.3)]
    SILENT = [(OK + b'Content-Length: 100\r\n\r\n{', 0), (b' ', 5)]
    SIZE = [(CHUNKED, 0), (b'0' * 60, 0.3)]
    TRAILER = [(CHUNKED, 0), (b'12\r\n{"candidates": []}\r\n0\r\n', 0), (b'X-Trailer: ' + b'a' * 60, 0.3)]
    HEADERS = [(b'HTTP/1.1 200 OK\r\nX-Pad: ' + b'a' * 80, 0.3)]

    def test_the_total_deadline_is_inside_the_lease_and_not_below_the_read_timeout(self):
        self.assertLess(S.TOTAL_DEADLINE_SECONDS, S.LEASE_SECONDS)
        self.assertGreaterEqual(S.TOTAL_DEADLINE_SECONDS, S.TIMEOUT_SECONDS)

    # -- plain HTTP ---------------------------------------------------------------------------------------------------
    def test_a_body_dripped_a_byte_per_timeout_is_cut_at_the_total_deadline(self):
        self.assertCut(self.http(self.serve(self.BODY)))

    def test_a_server_that_goes_silent_after_the_headers_is_cut_at_the_deadline_not_the_read_timeout(self):
        self.assertCut(self.http(self.serve(self.SILENT)), timeout=30)

    def test_a_chunk_size_line_dripped_forever_is_cut_at_the_deadline(self):
        self.assertCut(self.http(self.serve(self.SIZE)))

    def test_a_trailer_dripped_forever_is_cut_at_the_deadline(self):
        self.assertCut(self.http(self.serve(self.TRAILER)))

    def test_a_status_line_and_headers_dripped_forever_are_cut_at_the_deadline(self):
        self.assertCut(self.http(self.serve(self.HEADERS)))

    def test_a_prompt_answer_still_returns(self):
        out, _ = self.transport(self.http(self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])),
                                timeout=5, deadline=5)
        self.assertEqual(out, {'candidates': []})

    def test_a_prompt_chunked_answer_still_returns(self):
        out, _ = self.transport(self.http(self.serve([(self.CHUNKED + b'12\r\n{"candidates": []}\r\n0\r\n\r\n', 0)])),
                                timeout=5, deadline=5)
        self.assertEqual(out, {'candidates': []})

    # -- HTTPS: the production path -----------------------------------------------------------------------------------
    def test_https_a_prompt_answer_still_returns(self):
        out, _ = self.transport(self.https(self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)],
                                                      tls=True)), timeout=5, deadline=5)
        self.assertEqual(out, {'candidates': []})

    def test_https_a_body_dripped_a_byte_per_timeout_is_cut_at_the_total_deadline(self):
        self.assertCut(self.https(self.serve(self.BODY, tls=True)))

    def test_https_a_chunk_size_line_dripped_forever_is_cut_at_the_deadline(self):
        self.assertCut(self.https(self.serve(self.SIZE, tls=True)))

    def test_https_a_trailer_dripped_forever_is_cut_at_the_deadline(self):
        self.assertCut(self.https(self.serve(self.TRAILER, tls=True)))

    def test_https_headers_dripped_forever_are_cut_at_the_deadline(self):
        self.assertCut(self.https(self.serve(self.HEADERS, tls=True)))

    def test_https_a_server_silent_after_the_headers_is_cut_at_the_deadline_not_the_read_timeout(self):
        self.assertCut(self.https(self.serve(self.SILENT, tls=True)), timeout=30)

    def test_a_tls_handshake_that_never_answers_is_cut_at_the_deadline(self):
        self.assertCut(self.https(self.serve([], stall_handshake=True)), timeout=30)

    # -- connect: every address, then TLS, share one deadline ---------------------------------------------------------
    def test_two_unreachable_addresses_do_not_get_a_full_timeout_each(self):
        addrs = [self.blackhole('127.0.0.2'), self.blackhole('127.0.0.3')]
        self.assertCut(self.https(443, self.HOST), timeout=0.9, deadline=1.5, addrs=addrs)

    def test_three_unreachable_addresses_do_not_get_a_full_timeout_each(self):
        addrs = [self.blackhole(f'127.0.0.{n}') for n in (2, 3, 4)]
        self.assertCut(self.https(443, self.HOST), timeout=0.9, deadline=1.5, addrs=addrs)

    def test_a_dropped_syn_and_then_a_stalled_handshake_share_one_deadline(self):
        stalled = ('127.0.0.5', self.serve([], stall_handshake=True, addr='127.0.0.5'))
        self.assertCut(self.https(443, self.HOST), timeout=0.9, deadline=1.5, addrs=[self.blackhole('127.0.0.2'), stalled])

    def test_a_refused_first_address_falls_through_to_the_next(self):
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])
        closed = self.listener('127.0.0.6')
        dead = closed.getsockname()
        closed.close()                                   # nothing listens here: connection refused at once
        out, _ = self.transport(f'http://{self.HOST}:{port}/{{model}}', timeout=5, deadline=5,
                                addrs=[dead, ('127.0.0.1', port)])
        self.assertEqual(out, {'candidates': []})

    def test_an_address_family_the_host_cannot_open_falls_through_to_the_next_address(self):
        """No IPv6 on the host (errno 97) and getaddrinfo lists the AAAA first: the A record must still be tried."""
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])
        real = socket.socket

        class NoV6(real):
            def __init__(self, family=-1, *a, **k):
                if family == socket.AF_INET6:
                    raise OSError(97, 'Address family not supported by protocol')
                super().__init__(family, *a, **k)
        with mock.patch('socket.socket', NoV6):
            out, _ = self.transport(f'http://{self.HOST}:{port}/{{model}}', timeout=5, deadline=5,
                                    addrs=[('127.0.0.1', port)], v6=['::1'])
        self.assertEqual(out, {'candidates': []})

    def test_a_ssl_read_on_a_socket_the_watchdog_closed_is_a_timeout_not_a_value_error(self):
        """After the shutdown an SSLSocket read can raise ValueError (seen 1 time in 60); it must read as TimeoutError."""
        import http.client
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])

        def late_value_error(self_, *a, **k):
            time.sleep(1.0)                              # past the 0.5 s deadline: the watchdog has fired
            raise ValueError('Read on closed or unwrapped SSL socket.')
        with mock.patch.object(http.client.HTTPResponse, 'read', late_value_error):
            out, _ = self.transport(self.http(port), timeout=5, deadline=0.5)
        self.assertIsInstance(out, TimeoutError, repr(out))

    def test_an_incomplete_read_after_the_watchdog_fired_is_a_timeout(self):
        import http.client
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])

        def late_incomplete(self_, *a, **k):
            time.sleep(1.0)                              # past the 0.5 s deadline
            raise http.client.IncompleteRead(b'{')
        with mock.patch.object(http.client.HTTPResponse, 'read', late_incomplete):
            out, _ = self.transport(self.http(port), timeout=5, deadline=0.5)
        self.assertIsInstance(out, TimeoutError, repr(out))

    def test_a_clean_end_of_body_after_the_watchdog_fired_is_not_an_answer(self):
        import http.client
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])

        def late_eof(self_, *a, **k):
            time.sleep(1.0)                              # past the 0.5 s deadline; the socket is shut down; a clean EOF
            return b''
        with mock.patch.object(http.client.HTTPResponse, 'read', late_eof):
            out, _ = self.transport(self.http(port), timeout=5, deadline=0.5)
        self.assertIsInstance(out, TimeoutError, repr(out))

    def test_one_unreachable_address_times_out_as_a_timeout_error_not_a_url_error(self):
        # per-step timeout 0.9 s < deadline 1.5 s: the connect times out on its own, before the watchdog fires
        out, wall = self.transport(self.https(443, self.HOST), timeout=0.9, deadline=1.5, addrs=[self.blackhole('127.0.0.2')])
        self.assertIsInstance(out, TimeoutError, repr(out))
        self.assertLessEqual(wall, 1.5 + 0.6)

    def test_a_value_error_with_no_deadline_passed_is_not_hidden(self):
        import http.client
        port = self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])

        def broken(self_, *a, **k):
            raise ValueError('something else')
        with mock.patch.object(http.client.HTTPResponse, 'read', broken):
            out, _ = self.transport(self.http(port), timeout=5, deadline=5)
        self.assertIsInstance(out, ValueError)
        self.assertNotIsInstance(out, TimeoutError)

    def test_the_timer_is_cancelled_when_the_call_ends(self):
        out, _ = self.transport(self.http(self.serve([(self.OK + b'Content-Length: 18\r\n\r\n{"candidates": []}', 0)])),
                                timeout=5, deadline=5)
        self.assertEqual(out, {'candidates': []})
        time.sleep(0.3)
        self.assertEqual([t for t in threading.enumerate() if isinstance(t, threading.Timer)], [])


class OwnerCostReport(unittest.TestCase):
    def test_an_a2_grounding_reservation_is_its_own_action_not_a_conversation_turn(self):
        from omni_prod import owner_costs
        row = ('irs_1', 'a2-live', 'run-x', 'SETTLED', 'ESTIMATED', Decimal('0.1'), 'a2_grounding', None)
        self.assertEqual(owner_costs._intake_action(row)['action'], 'a2_grounding')
        row = row[:6] + ('conversation_turn',) + row[7:]
        self.assertEqual(owner_costs._intake_action(row)['action'], 'conversation_turn')


if __name__ == '__main__':
    unittest.main()
