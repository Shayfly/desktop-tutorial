"""Warehouse 120 (owner 2026-11-29: the frozen corpus; 2026-11-30: at most $5 per UTC calendar month): the collector's spend cap is code.
The Tavily class is the REAL one, driven through an injected opener (the HTTP seam); nothing here reaches the network."""
import importlib.util
import io
import json
import http.client
import os
import signal
import socket
import subprocess
import tempfile
import unittest
from functools import partial
from unittest import mock
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

from omni_prod import corpus_collector as C
from omni_prod.reference_catalog import CATEGORIES

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('corpus_insert_sql', ROOT / 'scripts' / 'corpus_insert_sql.py')
INSERT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(INSERT)

HE = 'אנחנו מסעדה משפחתית בלב העיר ומגישים אוכל ביתי טרי מדי יום עם חומרי גלם מעולים ושירות חם ואישי לכל אורח ואורח '
GOOD = f'<html><head><title>פטוש | מסעדה</title></head><body>{HE}טלפון 04-8507061 רחוב הנמל 12 חיפה</body></html>'


class Base(unittest.TestCase):
    """Every test has a wall-clock guard: a mutation that removes a bound must fail fast, not hang the control run."""
    LIMIT = 40

    def setUp(self):
        def boom(signum, frame):
            raise AssertionError(f'test exceeded {self.LIMIT} s (an unbounded loop?)')
        self._old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(self.LIMIT)

    def tearDown(self):
        signal.alarm(0)
        signal.signal(signal.SIGALRM, self._old)


def run(*args, **kw):
    """C.run with a no-op preflight (the real one needs DNS); the preflight's own tests pass theirs."""
    kw.setdefault('preflight', lambda fetch: None)
    return C.run(*args, **kw)


class FakeHttp:
    """The opener of Tavily: GET /usage reports calls made * credits; POST /search and /map cost what they cost."""
    def __init__(self, results=None, map_pages=4, usage_body=None, external=0):
        self.calls, self.credits, self.results, self.map_pages = [], external, results or [], map_pages
        self.usage_body = usage_body
        self.usage_dies_after_paid = None       # int: GET /usage fails once this many paid calls were made

    def __call__(self, req, timeout=0):
        path = req.full_url.removeprefix(C.TAVILY)
        self.calls.append((req.get_method(), path))
        if path == '/usage':
            if self.usage_dies_after_paid is not None \
                    and sum(1 for c in self.calls if c[0] == 'POST') >= self.usage_dies_after_paid:
                raise urllib.error.URLError('usage is down')
            body = self.usage_body if self.usage_body is not None else {'key': {'usage': self.credits}}
        elif path == '/search':
            self.credits += 1
            body = {'results': self.results, 'usage': {'credits': 1}}
        else:
            self.credits += 1
            body = {'results': [f'https://{json.loads(req.data)["url"].split("//")[1]}/p{i}' for i in range(self.map_pages)]}
        return io.BytesIO(json.dumps(body).encode())  # context-manager-less: wrapped below


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_of(fake):
    return lambda req, timeout=0: _Resp(fake(req, timeout).getvalue())


def tavily_with(fake, cap=C.CAP_USD, ledger=None):
    t = C.Tavily('k', opener=opener_of(fake))
    t.guard = C.SpendGuard(t.usage_credits, ledger, cap)
    return t


class TheCap(Base):
    def test_the_cap_is_five_dollars_per_month_at_the_list_price(self):
        self.assertEqual(C.CAP_USD, 5.0)
        self.assertEqual(C.MAX_CREDITS, 625)
        self.assertLessEqual(C.MAX_CREDITS * C.USD_PER_CREDIT, C.CAP_USD)

    def test_a_call_that_would_pass_the_cap_is_never_sent(self):
        fake = FakeHttp(results=[])
        t = tavily_with(fake, cap=0.024)          # 3 credits
        for _ in range(3):
            t.search('q')
        before = len(fake.calls)
        with self.assertRaises(C.BudgetExceeded):
            t.search('q')
        self.assertEqual([c for c in fake.calls[before:] if c[1] != '/usage'], [], 'the paid call must not be sent')

    def test_the_worst_case_of_a_map_is_reserved_before_it_is_sent(self):
        fake = FakeHttp()
        t = tavily_with(fake, cap=0.024)          # 3 credits: a map's worst case fits exactly once, not after a search
        t.search('q')
        with self.assertRaises(C.BudgetExceeded):
            t.map_urls('https://a.co.il')
        self.assertNotIn(('POST', '/map'), fake.calls)

    def test_spend_made_by_someone_else_on_the_same_key_counts(self):
        fake = FakeHttp()
        t = tavily_with(fake, cap=0.016)          # 2 credits
        fake.credits += 5                         # the meter moves behind our back
        with self.assertRaises(C.BudgetExceeded):
            t.search('q')

    def test_an_unreadable_or_unknown_usage_stops_the_run(self):
        for body in ({}, {'key': {}}, {'key': {'usage': 'many'}}, {'key': {'usage': -1}}, {'key': {'usage': True}}):
            with self.assertRaises(C.MeteringError, msg=str(body)):
                tavily_with(FakeHttp(usage_body=body))

        def boom(req, timeout=0):
            raise urllib.error.URLError('down')
        t = C.Tavily('k', opener=boom)
        with self.assertRaises(C.MeteringError):
            C.SpendGuard(t.usage_credits)

    def test_earlier_runs_count_from_the_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            led.write_text(json.dumps({'months': {C.SpendGuard(lambda: 0).month: {'credits': 624}}}))
            t = tavily_with(FakeHttp(), ledger=led)
            with self.assertRaises(C.BudgetExceeded):
                t.map_urls('https://a.co.il')
            led.write_text('not json')
            with self.assertRaises(C.MeteringError):
                C.SpendGuard(lambda: 0, led)

    def test_the_cap_cannot_be_raised_and_the_price_cannot_be_lowered(self):
        with self.assertRaises(ValueError):
            C.SpendGuard(lambda: 0, None, 5.01)
        with self.assertRaises(ValueError):
            C.SpendGuard(lambda: 0, None, 5, usd_per_credit=0.004)

    def test_a_paid_call_without_a_guard_is_refused(self):
        t = C.Tavily('k', opener=opener_of(FakeHttp()))
        with self.assertRaises(C.MeteringError):
            t.search('q')

    def test_the_plan_says_how_many_months_the_worst_case_needs(self):
        p = C.plan(out_dir=Path(tempfile.mkdtemp()))
        self.assertEqual(len(p['categories_to_collect']), 32)
        self.assertEqual(p['cap_usd_per_month'], 5.0)
        self.assertEqual(p['months_needed_worst_case'], -(-p['worst_case_credits'] // C.MAX_CREDITS))
        self.assertGreater(p['months_needed_worst_case'], 1, 'the worst case does not fit one month, and the plan says so')


def at(year, month, day=15, hour=12):
    return lambda: datetime(year, month, day, hour, tzinfo=timezone.utc)


class TheMonthlyBudget(Base):
    """The owner, 2026-11-30: "כן עד 5 דולר כל חודש אלא אם כן עברת את התקציב אז תשאל לעוד תקציב"."""

    def ledger(self, d, months):
        led = Path(d) / C.LEDGER_NAME
        led.write_text(json.dumps({'months': {k: {'credits': v} for k, v in months.items()}}))
        return led

    def test_the_month_is_spent_up_to_625_credits_and_the_call_after_is_refused_with_the_ask(self):
        with tempfile.TemporaryDirectory() as d:
            led = self.ledger(d, {'2026-11': 620})
            g = C.SpendGuard(lambda: 0, led, now=at(2026, 11, 30, 23))
            g.charge(5)                                   # 625: exactly the cap, allowed
            with self.assertRaises(C.BudgetExceeded) as cm:
                g.charge(1)
        msg = str(cm.exception)
        self.assertIn('ask the owner for more budget', msg)
        self.assertIn('not raised automatically', msg)
        self.assertIn('2026-11', msg)

    def test_a_new_month_starts_from_zero_and_keeps_the_old_months_in_the_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            led = self.ledger(d, {'2026-11': 625})
            with self.assertRaises(C.BudgetExceeded):
                C.SpendGuard(lambda: 0, led, now=at(2026, 11, 30, 23)).charge(1)
            g = C.SpendGuard(lambda: 0, led, now=at(2026, 12, 1, 0))
            g.charge(625)                                 # the whole new month is available
            with self.assertRaises(C.BudgetExceeded):
                g.charge(1)
            g.save_ledger()
            saved = json.loads(led.read_text())['months']
        self.assertEqual(saved['2026-11']['credits'], 625)
        self.assertEqual(saved['2026-12']['credits'], 625)

    def test_the_months_are_utc_not_local(self):
        with tempfile.TemporaryDirectory() as d:
            led = self.ledger(d, {'2026-11': 625})
            late = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)
            self.assertEqual(C.SpendGuard(lambda: 0, led, now=lambda: late).month, '2026-11')
            with self.assertRaises(ValueError):
                C.SpendGuard(lambda: 0, led, now=lambda: datetime(2026, 12, 1, 1))     # a naive time is refused

    def test_spend_data_that_is_missing_or_unknown_fails_closed(self):
        bad = ['{"credits_total": 3}',                                   # the old all-time format: no month to attribute
               '{"months": []}', '{"months": {"2026-11": 5}}', '{"months": {"2026-11": {"credits": -1}}}',
               '{"months": {"2026-11": {"credits": true}}}', '{"months": {"2026-13": {"credits": 1}}}',
               '{"months": {"November": {"credits": 1}}}', '{"months": {"2026-11": {}}}', '[]', '']
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            for text in bad:
                led.write_text(text)
                with self.assertRaises(C.MeteringError, msg=text):
                    C.SpendGuard(lambda: 0, led, now=at(2026, 11))
        with self.assertRaises(C.MeteringError):                          # no meter reading: no spend either
            C.SpendGuard(lambda: 'many', None, now=at(2026, 11))

    def test_a_run_over_the_monthly_cap_stops_loudly_with_the_ask_and_exit_3(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}])
        t = C.Tavily('k', opener=opener_of(fake))
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            month = C.SpendGuard(lambda: 0).month
            self.ledger(d, {month: 625})
            code = run(['--run', '--category', 'bakeries'], tavily=t, fetch=lambda u: (GOOD, {}, 0.4),
                         out_dir=Path(d), stdout=out)
        self.assertEqual(code, 3)
        self.assertIn('STOP (budget)', out.getvalue())
        self.assertIn('ask the owner for more budget', out.getvalue())
        self.assertEqual([c for c in fake.calls if c[1] != '/usage'], [], 'no paid call after the budget is used up')


class TheRun(Base):
    def test_dry_run_touches_no_network_and_reads_no_key(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run([], environ={}, out_dir=Path(d), stdout=out, tavily=None)
        self.assertEqual(code, 0)
        self.assertIn('DRY RUN', out.getvalue())

    def test_a_paid_run_without_a_key_is_refused(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(['--run'], environ={}, out_dir=Path(d), stdout=out), 2)
        self.assertIn('REFUSED', out.getvalue())

    def test_an_unknown_category_is_loud(self):
        self.assertEqual(run(['--category', 'nope'], stdout=io.StringIO()), 2)

    def test_a_run_stops_at_the_cap_and_writes_the_ledger(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}, {'url': 'https://b.co.il'}, {'url': 'https://c.co.il'}])
        t = C.Tavily('k', opener=opener_of(fake))
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--cap-usd', '0.08', '--category', 'bakeries', '--category', 'cafes'], tavily=t,
                         fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
            ledger = json.loads((Path(d) / C.LEDGER_NAME).read_text())
        self.assertEqual(code, 3, out.getvalue())
        self.assertIn('STOP (budget)', out.getvalue())
        month = C.SpendGuard(lambda: 0).month
        self.assertLessEqual(ledger['months'][month]['credits'], 10)     # cap 0.08 = 10 credits
        self.assertLessEqual(fake.credits, 10)

    def test_a_full_category_writes_what_the_insert_script_reads(self):
        res = [{'url': f'https://site{i}.co.il/menu'} for i in range(6)]
        fake = FakeHttp(results=res)
        t = tavily_with(fake)
        with tempfile.TemporaryDirectory() as d:
            r = C.collect_category('bakeries', t, fetch=lambda u: (GOOD, {}, 0.4))
            path = C.write_category(r, Path(d))
            with self.assertRaises(FileExistsError):
                C.write_category(r, Path(d))
        self.assertEqual(len(r['accepted']), 5)
        self.assertEqual(len({a['url'] for a in r['accepted']}), 5)
        self.assertIn('ON CONFLICT (url) DO NOTHING', INSERT.statement(r))
        self.assertTrue(path.name == 'bakeries.json')

    def test_the_same_site_is_never_taken_twice(self):
        fake = FakeHttp(results=[{'url': 'https://same.co.il/a'}, {'url': 'https://same.co.il/b'}])
        r = C.collect_category('cafes', tavily_with(fake), fetch=lambda u: (GOOD, {}, 0.4))
        self.assertEqual(len(r['accepted']), 1)


def resolver_of(table):
    """A getaddrinfo stand-in: host -> [ip, ...]; an unknown host does not resolve."""
    def resolve(host, port, type=0):
        if host not in table:
            raise socket.gaierror('no such host')
        return [(socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, port)) for ip in table[host]]
    return resolve


class _Page(_Resp):
    class headers:
        get_content_charset = staticmethod(lambda: 'utf-8')

        @staticmethod
        def items():
            return [('Content-Type', 'text/html')]


def _no_network(req, timeout=0):
    raise AssertionError(f'a connection was opened to {req.full_url}')


class TheLedgerSurvivesADeadMeter(Base):
    """Review of #607, blocker: save_ledger() called the meter, so a dead /usage lost the spend already paid for."""

    def _run(self, fake, d):
        t = C.Tavily('k', opener=opener_of(fake))
        out = io.StringIO()
        code = run(['--run', '--category', 'bakeries'], tavily=t, fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
        return code, out.getvalue()

    def test_usage_failing_after_paid_calls_still_leaves_their_spend_in_the_ledger(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}, {'url': 'https://b.co.il'}, {'url': 'https://c.co.il'}])
        fake.usage_dies_after_paid = 4                  # 3 searches + 1 map paid, then /usage is down
        with tempfile.TemporaryDirectory() as d:
            code, out = self._run(fake, d)
            ledger = json.loads((Path(d) / C.LEDGER_NAME).read_text())
            leftovers = [f.name for f in Path(d).iterdir() if f.name.endswith('.tmp')]
        paid = sum(1 for c in fake.calls if c[0] == 'POST')
        self.assertEqual(paid, 4)
        self.assertEqual(code, 1, out)
        self.assertIn('STOP (error)', out)
        month = C.SpendGuard(lambda: 0).month
        # 3 searches (1 each) + one map reserved at its worst case (3): never less than what was reserved and paid
        self.assertEqual(ledger['months'][month]['credits'], 6)
        self.assertGreaterEqual(ledger['months'][month]['credits'], fake.credits)
        self.assertEqual(leftovers, [])

    def test_saving_never_calls_the_meter(self):
        reads = []
        with tempfile.TemporaryDirectory() as d:
            g = C.SpendGuard(lambda: reads.append(1) or 0, Path(d) / C.LEDGER_NAME)
            g.charge(2)
            before = len(reads)
            g.save_ledger()
            g.recorded()
            self.assertEqual(len(reads), before)
            self.assertEqual(json.loads((Path(d) / C.LEDGER_NAME).read_text())['months'][g.month]['credits'], 2)

    def test_the_ledger_is_replaced_atomically_and_a_failed_replace_keeps_the_old_one(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            led.write_text(json.dumps({'months': {'2026-11': {'credits': 7}}}))
            g = C.SpendGuard(lambda: 0, led, now=at(2026, 12))
            with mock.patch.object(C.os, 'replace', side_effect=OSError('disk')):
                with self.assertRaises(OSError):
                    g.charge(3)                       # the charge saves the reservation first, and that save fails
            self.assertEqual(json.loads(led.read_text())['months'], {'2026-11': {'credits': 7}})
            with mock.patch.object(C.os, 'replace', wraps=os.replace) as spy:
                g.save_ledger()
            spy.assert_called_once()
            self.assertEqual(json.loads(led.read_text())['months']['2026-12']['credits'], 3)


class TheLedgerLock(Base):
    def test_a_second_run_in_the_same_checkout_refuses_to_start(self):
        fake = FakeHttp(results=[])
        with tempfile.TemporaryDirectory() as d:
            with C.ledger_lock(Path(d) / C.LEDGER_NAME):
                out = io.StringIO()
                code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)),
                             out_dir=Path(d), stdout=out)
            self.assertEqual(code, 4)
            self.assertIn('REFUSED', out.getvalue())
            self.assertEqual(fake.calls, [], 'a refused run makes no call, not even /usage')
            out = io.StringIO()                      # released: the next run starts
            self.assertEqual(run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)),
                                   fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out), 0, out.getvalue())


class TheFetchOnlyReachesPublicPages(Base):
    PUBLIC = {'shop.co.il': ['93.184.216.34']}

    def fetch(self, url, table=None, opener=_no_network):
        return C.fetch_home(url, opener=opener, resolver=resolver_of(table if table is not None else self.PUBLIC))

    def test_hosts_that_resolve_to_a_private_or_local_address_are_refused_before_any_connection(self):
        table = {'localhost.': ['127.0.0.1'], '0x7f000001': ['127.0.0.1'], '::ffff:7f00:1': ['::ffff:7f00:1'],
                 'meta.co.il': ['169.254.169.254'], 'lan.co.il': ['10.0.0.5'], 'six.co.il': ['::1'],
                 'mixed.co.il': ['93.184.216.34', '192.168.1.1'], 'any.co.il': ['0.0.0.0'], 'mc.co.il': ['224.0.0.1'],
                 'll6.co.il': ['fe80::1']}
        for url in ('http://[::ffff:7f00:1]/', 'http://localhost./', 'http://0x7f000001/', 'http://meta.co.il/',
                    'http://lan.co.il/', 'http://six.co.il/', 'http://mixed.co.il/', 'http://any.co.il/',
                    'http://mc.co.il/', 'http://ll6.co.il/'):
            with self.assertRaises(C.UnsafeUrl, msg=url):
                self.fetch(url, table)

    def test_the_real_resolver_refuses_the_literal_forms_without_any_network(self):
        for url in ('http://[::ffff:7f00:1]/', 'http://127.0.0.1/', 'http://[::1]/', 'http://169.254.169.254/'):
            with self.assertRaises(C.UnsafeUrl, msg=url):
                C.fetch_home(url, opener=_no_network)

    def test_only_http_and_https(self):
        for url in ('ftp://shop.co.il/', 'file:///etc/passwd', 'gopher://shop.co.il/'):
            with self.assertRaises(C.UnsafeUrl, msg=url):
                self.fetch(url)

    def test_a_public_page_is_fetched(self):
        html, headers, seconds, final = self.fetch('https://shop.co.il/', opener=lambda req, timeout=0: _Page(GOOD.encode()))
        self.assertIn('פטוש', html)

    def test_a_redirect_to_a_private_address_is_refused_and_not_followed(self):
        seen = []

        def opener(req, timeout=0):
            seen.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 302, 'Found', {'Location': 'http://127.0.0.1/admin'}, None)
        with self.assertRaises(C.UnsafeUrl):
            self.fetch('https://shop.co.il/', opener=opener)
        self.assertEqual(seen, ['https://shop.co.il/'], 'the redirect target was never requested')

    def test_a_redirect_to_a_public_page_is_followed_by_hand_and_at_most_three_times(self):
        table = {'shop.co.il': ['93.184.216.34'], 'www.shop.co.il': ['93.184.216.35']}
        calls = []

        def one_hop(req, timeout=0):
            calls.append(req.full_url)
            if req.full_url == 'https://shop.co.il/':
                raise urllib.error.HTTPError(req.full_url, 301, 'Moved', {'Location': 'https://www.shop.co.il/he'}, None)
            return _Page(GOOD.encode())
        self.fetch('https://shop.co.il/', table, one_hop)
        self.assertEqual(calls, ['https://shop.co.il/', 'https://www.shop.co.il/he'])
        loop = []

        def forever(req, timeout=0):
            loop.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 302, 'Found', {'Location': '/again'}, None)
        with self.assertRaises(C.UnsafeUrl):
            self.fetch('https://shop.co.il/', table, forever)
        self.assertEqual(len(loop), 4, 'the first request plus three redirects, then stop')

    def test_the_collector_rejects_such_candidates_without_a_connection(self):
        urls = ['http://[::ffff:7f00:1]/', 'http://localhost./', 'http://0x7f000001/', 'ftp://shop.co.il/x']
        fake = FakeHttp(results=[{'url': u} for u in urls])
        fetch = partial(C.fetch_home, opener=_no_network,
                        resolver=resolver_of({'localhost.': ['127.0.0.1'], '0x7f000001': ['127.0.0.1'],
                                              '::ffff:7f00:1': ['::ffff:7f00:1'], 'shop.co.il': ['93.184.216.34']}))
        with self.assertRaises(C.NothingFetched) as cm:        # nothing was fetched, so nothing was judged
            C.collect_category('cafes', tavily_with(fake), fetch=fetch)
        rejected = cm.exception.partial['rejected']
        self.assertEqual(cm.exception.partial['accepted'], [])
        self.assertTrue(all('UnsafeUrl' in x['reason'] or 'not a public host' in x['reason'] for x in rejected), rejected)
        self.assertGreaterEqual(len(rejected), 3)

    def test_a_mapped_private_or_link_local_address_is_refused_and_a_mapped_public_one_is_not(self):
        for ip in ('::ffff:10.0.0.5', '::ffff:169.254.169.254', '::ffff:192.168.1.1'):
            with self.assertRaises(C.UnsafeUrl, msg=ip):
                C.check_public_url('http://h.co.il/', resolver_of({'h.co.il': [ip]}))
        C.check_public_url('http://h.co.il/', resolver_of({'h.co.il': ['::ffff:93.184.216.34']}))


class _Trickle(io.BytesIO):
    """A response that never ends: every read returns data, so no per-operation socket timeout would ever fire."""
    class headers:
        get_content_charset = staticmethod(lambda: 'utf-8')

        @staticmethod
        def items():
            return []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b'x' * min(n, 65536)


class TheFetchHasAWallClockDeadline(Base):
    def test_a_slow_trickle_is_cut_by_the_total_deadline_not_by_per_read_timeouts(self):
        ticks = iter(range(0, 10_000))
        with self.assertRaises(TimeoutError):
            C.fetch_home('https://shop.co.il/', opener=lambda req, timeout=0: _Trickle(),
                         resolver=resolver_of({'shop.co.il': ['93.184.216.34']}), clock=lambda: next(ticks))

    def test_a_fast_endless_body_is_cut_at_two_megabytes(self):
        html, _h, _s, _f = C.fetch_home('https://shop.co.il/', opener=lambda req, timeout=0: _Trickle(),
                                    resolver=resolver_of({'shop.co.il': ['93.184.216.34']}), clock=lambda: 0.0)
        self.assertEqual(len(html), C.MAX_BODY)


class TheRunKeepsWhatItPaidFor(Base):
    def test_a_repeated_category_is_planned_and_collected_once(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            run(['--category', 'bakeries', '--category', 'bakeries', '--category', 'cafes'], out_dir=Path(d), stdout=out)
        plan = json.loads(out.getvalue().split('DRY RUN')[0])
        self.assertEqual(plan['categories_to_collect'], ['bakeries', 'cafes'])
        self.assertEqual(plan['worst_case_credits'], 2 * (3 + 10 * 3))

    def test_a_category_stopped_by_the_budget_keeps_its_accepted_sites_apart_from_the_complete_ones(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}, {'url': 'https://b.co.il'}, {'url': 'https://c.co.il'}])
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--cap-usd', '0.08', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)),
                         fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
            names = sorted(f.name for f in Path(d).iterdir())
            kept = [json.loads((Path(d) / n).read_text()) for n in names if '.partial-' in n]
        self.assertEqual(code, 3, out.getvalue())
        self.assertNotIn('bakeries.json', names, 'a partial category is not a complete one')
        self.assertEqual(len(kept), 1, names)
        self.assertEqual(len(kept[0]['accepted']), 2)     # cap 10 credits: search 3 + two maps of 3, the third map is refused


class TheCapIsGlobal(Base):
    """Review of #607, B1: the $5 per month held only inside one checkout. Tavily's meter is the global source."""

    def _run(self, meter, results=()):
        fake = FakeHttp(results=list(results), external=meter)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:                          # a fresh checkout: no ledger at all
            code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)),
                         fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
        return code, out.getvalue(), [c for c in fake.calls if c[0] == 'POST']

    def test_a_second_checkout_with_an_empty_ledger_and_a_used_up_meter_refuses_with_no_paid_call(self):
        code, out, paid = self._run(625)
        self.assertEqual(code, 3, out)
        self.assertIn('ask the owner for more budget', out)
        self.assertEqual(paid, [])

    def test_a_meter_at_624_allows_one_credit_and_then_stops(self):
        code, out, paid = self._run(624, results=[{'url': 'https://a.co.il/x'}])
        self.assertEqual(code, 3, out)
        self.assertEqual(paid, [('POST', '/search')])

    def test_the_start_is_the_larger_of_the_ledger_and_the_meter(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            led.write_text(json.dumps({'months': {'2026-12': {'credits': 100}}}))
            self.assertEqual(C.SpendGuard(lambda: 300, led, now=at(2026, 12)).recorded(), 300)
            led.write_text(json.dumps({'months': {'2026-12': {'credits': 400}}}))
            self.assertEqual(C.SpendGuard(lambda: 300, led, now=at(2026, 12)).recorded(), 400)

    def test_a_run_that_crosses_a_month_boundary_stops_at_the_next_charge(self):
        clock = [at(2026, 11, 30, 23)()]
        g = C.SpendGuard(lambda: 0, None, now=lambda: clock[0])
        g.charge(1)
        clock[0] = datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc)
        with self.assertRaises(C.MeteringError):
            g.charge(1)


class TheLedgerIsOnDiskBeforeEveryPaidCall(Base):
    """Review of #607, S3: SIGKILL between categories lost 33 credits. The state a kill would leave is read at each request."""

    def test_at_every_paid_request_the_ledger_already_holds_the_worst_case_so_far(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            fake = FakeHttp(results=[{'url': f'https://s{i}.co.il/'} for i in range(6)])
            seen_on_disk, worst, total = [], {'/search': 1, '/map': 3}, [0]

            def opener(req, timeout=0):
                path = req.full_url.removeprefix(C.TAVILY)
                if path in worst:
                    total[0] += worst[path]
                    seen_on_disk.append((json.loads(led.read_text())['months'], total[0]))
                return opener_of(fake)(req, timeout)
            out = io.StringIO()
            run(['--run', '--category', 'bakeries', '--category', 'cafes'], tavily=C.Tavily('k', opener=opener),
                  fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
        self.assertGreater(len(seen_on_disk), 8)
        month = C.SpendGuard(lambda: 0).month
        for months, reserved in seen_on_disk:
            self.assertGreaterEqual(months[month]['credits'], reserved)


class TheRunStopsLoudlyWhenNothingCanBeFetched(Base):
    """Review of #607, S1: with no DNS every page was rejected, the category was written complete and the exit was 0."""

    def test_no_dns_stops_the_run_writes_no_complete_category_and_names_the_cause(self):
        fake = FakeHttp(results=[{'url': f'https://real-business-{i}.co.il/'} for i in range(10)])
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--category', 'cafes', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)),
                         fetch=partial(C.fetch_home, opener=_no_network, resolver=resolver_of({})), out_dir=Path(d), stdout=out)
            names = sorted(f.name for f in Path(d).iterdir() if f.suffix == '.json')
            partial_rows = [json.loads(f.read_text()) for f in Path(d).glob('cafes.partial-*.json')]
            plan_after = C.plan(['cafes'], Path(d))
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn('could not be fetched or resolved', out.getvalue())
        self.assertNotIn('cafes.json', names)
        self.assertEqual(plan_after['categories_to_collect'], ['cafes'])
        self.assertEqual(len(partial_rows), 1)
        self.assertTrue(all('condition 4' not in r['reason'] and 'not fetched' in r['reason'] for r in partial_rows[0]['rejected']))
        self.assertNotIn('bakeries', out.getvalue().split('STOP')[1], 'the run stopped at the first category')


class TheSameSiteIsOnceAcrossRuns(Base):
    """Review of #607, S2: dedupe was by scheme://netloc and only inside one run."""
    VARIANTS = ['https://www.x.co.il/', 'https://x.co.il/', 'http://x.co.il/', 'https://X.co.il:443/']

    def test_case_www_scheme_and_port_do_not_make_a_second_site(self):
        fake = FakeHttp(results=[{'url': u} for u in self.VARIANTS])
        r = C.collect_category('cafes', tavily_with(fake), fetch=lambda u: (GOOD, {}, 0.4))
        self.assertEqual(len(r['accepted']), 1)

    def test_a_site_in_an_earlier_complete_file_is_skipped_but_a_partial_one_is_not(self):
        fake = FakeHttp(results=[{'url': u} for u in self.VARIANTS])
        with tempfile.TemporaryDirectory() as d:
            old = {'category': 'bakeries', 'accepted': [{'url': 'https://www.x.co.il'}], 'rejected': []}
            (Path(d) / 'bakeries.json').write_text(json.dumps(old))
            self.assertEqual(C.collected_hosts(Path(d)), {'x.co.il'})
            out = io.StringIO()
            run(['--run', '--category', 'cafes'], tavily=C.Tavily('k', opener=opener_of(fake)),
                  fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
            self.assertEqual(json.loads((Path(d) / 'cafes.json').read_text())['accepted'], [])
            (Path(d) / 'bakeries.json').unlink()
            (Path(d) / 'bakeries.partial-20261204T000000Z.json').write_text(json.dumps(old))
            self.assertEqual(C.collected_hosts(Path(d)), set())

    def test_a_collected_file_in_an_unknown_shape_refuses_the_run(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'bakeries.json').write_text('[1]')
            code = run(['--run', '--category', 'cafes'], tavily=C.Tavily('k', opener=opener_of(FakeHttp())), out_dir=Path(d), stdout=out)
        self.assertEqual(code, 2)
        self.assertIn('REFUSED', out.getvalue())


class TheSettleShapeIsChecked(Base):
    def test_a_non_numeric_usage_credits_in_a_response_stops_cleanly_and_keeps_the_reservation(self):
        class Bad(FakeHttp):
            def __call__(self, req, timeout=0):
                if req.full_url.endswith('/search'):
                    self.calls.append(('POST', '/search'))
                    return io.BytesIO(json.dumps({'results': [{'url': 'https://a.co.il/'}], 'usage': {'credits': 'n/a'}}).encode())
                return super().__call__(req, timeout)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--category', 'cafes'], tavily=C.Tavily('k', opener=opener_of(Bad())), out_dir=Path(d), stdout=out)
            ledger = json.loads((Path(d) / C.LEDGER_NAME).read_text())['months']
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn('unknown shape', out.getvalue())
        self.assertEqual(list(ledger.values())[0]['credits'], 1)


def _clone_dirs(d):
    """Two separate clones (not worktrees) of one repository, plus a user home they share."""
    src = Path(d) / 'src'
    src.mkdir()
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'init', '-q', str(src)], check=True, capture_output=True)
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', str(src), 'commit', '-q', '--allow-empty', '-m', 'x'],
                   check=True, capture_output=True)
    for n in ('cloneA', 'cloneB'):
        subprocess.run(['git', 'clone', '-q', str(src), str(Path(d) / n)], check=True, capture_output=True)
    home = Path(d) / 'home'
    home.mkdir()
    return Path(d) / 'cloneA', Path(d) / 'cloneB', {'HOME': str(home)}


class TheLedgerIsPerUser(Base):
    """Review of #607, round 4, S1: the ledger was per git common dir, so two clones had two ledgers and two locks."""

    def _path_in(self, clone, environ):
        with mock.patch.object(C, 'ROOT', clone), mock.patch.object(C, 'OUT_DIR', clone / 'corpus' / 'collected'):
            return C.default_ledger_path(C.OUT_DIR, environ)

    def test_two_separate_clones_see_one_ledger_and_one_lock_and_the_second_gets_only_what_is_left(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, env = _clone_dirs(d)
            pa, pb = self._path_in(a, env), self._path_in(b, env)
            self.assertEqual(pa, pb)
            self.assertEqual(pa, Path(env['HOME']) / '.local' / 'state' / '148ai' / C.LEDGER_NAME)
            with C.ledger_lock(pa):
                with self.assertRaises(C.LedgerBusy):
                    with C.ledger_lock(pb):
                        pass
            now = at(2026, 12, 20)
            cap = 0.08                                               # 10 credits: the reviewer's 400 + 625 scaled to 4 + 10
            ga = C.SpendGuard(lambda: 0, pa, cap, now=now)           # a meter that lags at 0 for the whole run
            for _ in range(4):
                ga.charge(1)
                ga.settle(1, 1)
            gb = C.SpendGuard(lambda: 0, pb, cap, now=now)
            allowed = 0
            with self.assertRaises(C.BudgetExceeded):
                for _ in range(50):                                  # bounded: a broken cap must fail, not hang
                    gb.charge(1)
                    gb.settle(1, 1)
                    allowed += 1
            self.assertEqual(allowed, 6)

    def test_a_meter_reset_mid_month_never_lowers_spent_with_the_per_user_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            _a, _b, env = _clone_dirs(d)
            path = C.shared_ledger_path(env)
            meter = {'v': 0}
            ga = C.SpendGuard(lambda: meter['v'], path, 0.08, now=at(2026, 12, 20))
            for _ in range(8):
                ga.charge(1)
                meter['v'] += 1
                ga.settle(1, 1)
            meter['v'] = 0                                           # the key's billing period resets
            gb = C.SpendGuard(lambda: meter['v'], path, 0.08, now=at(2026, 12, 20))
            self.assertTrue(any('reset' in n for n in gb.notes), gb.notes)
            self.assertEqual(gb.recorded(), 8)

    def test_no_home_and_no_state_dir_refuses_and_a_relative_state_dir_too(self):
        for env in ({}, {'HOME': ''}, {'HOME': 'relative'}, {'XDG_STATE_HOME': 'relative'}):
            with self.assertRaises(C.MeteringError, msg=str(env)):
                C.shared_ledger_path(env)
        self.assertEqual(C.shared_ledger_path({'XDG_STATE_HOME': '/x/state', 'HOME': '/h'}), Path('/x/state/148ai') / C.LEDGER_NAME)

    def test_the_real_collection_directory_uses_the_user_ledger_and_a_scratch_one_its_own(self):
        env = {'HOME': '/h'}
        self.assertEqual(C.default_ledger_path(C.OUT_DIR, env), C.shared_ledger_path(env))
        self.assertEqual(C.default_ledger_path(Path('/x/y'), env), Path('/x/y') / C.LEDGER_NAME)

    def test_an_unusable_ledger_place_is_a_clean_refusal_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            blocker = Path(d) / 'file'
            blocker.write_text('x')
            for led in (blocker / 'sub' / C.LEDGER_NAME, Path(d)):               # parent is a file; the path is a directory
                out = io.StringIO()
                code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(FakeHttp())),
                           out_dir=Path(d) / 'out', stdout=out, ledger_path=led)
                self.assertEqual(code, 2, out.getvalue())
                self.assertIn('REFUSED', out.getvalue())


class ThePreflight(Base):
    """Review of #607, round 4, S2: with no DNS the run spent 3 credits before it noticed. The preflight is free."""

    def test_no_dns_refuses_before_any_call_to_tavily_not_even_the_meter(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/'}])
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = C.run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)), out_dir=Path(d),
                         stdout=out, fetch=partial(C.fetch_home, opener=_no_network, resolver=resolver_of({})),
                         preflight=lambda fetch: C.check_public_url(C.PREFLIGHT_URL, resolver_of({})) or fetch(C.PREFLIGHT_URL))
        self.assertEqual(code, 2, out.getvalue())
        self.assertIn('no DNS/egress here', out.getvalue())
        self.assertEqual(fake.calls, [])

    def test_the_default_preflight_resolves_a_known_host_then_fetches_one_page(self):
        seen = []
        with mock.patch.object(C, 'check_public_url', side_effect=lambda u, r=None: seen.append(('check', u))):
            C.default_preflight(lambda u: seen.append(('fetch', u)))
        self.assertEqual(seen, [('check', C.PREFLIGHT_URL), ('fetch', C.PREFLIGHT_URL)])

    def test_a_failing_page_fetch_refuses_too(self):
        out = io.StringIO()
        fake = FakeHttp()
        with tempfile.TemporaryDirectory() as d:
            def fetch(u):
                raise OSError('egress closed')
            code = C.run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(fake)), out_dir=Path(d),
                         stdout=out, fetch=fetch, preflight=lambda f: f(C.PREFLIGHT_URL))
        self.assertEqual(code, 2)
        self.assertEqual(fake.calls, [])


class TheTavilyReplyIsChecked(Base):
    """Review of #607, round 4, S3 and N4."""

    def test_a_reply_cut_off_mid_body_stops_with_a_partial_and_a_stop_line(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}, {'url': 'https://b.co.il/x'}])
        maps = []

        def opener(req, timeout=0):
            if req.full_url.endswith('/map'):
                maps.append(1)
                if len(maps) == 2:                      # the second /map is billed and its body is cut off
                    fake.calls.append(('POST', '/map'))
                    return _CutResp()
            return opener_of(fake)(req, timeout)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener),
                       fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
            kept = [json.loads(f.read_text()) for f in Path(d).glob('bakeries.partial-*.json')]
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn('STOP (error)', out.getvalue())
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(kept[0]['accepted']), 1, 'what was already paid for survives')

    def test_replies_of_the_wrong_type_are_a_clean_stop(self):
        for body in ({'results': 'oops'}, {'results': [1, 2]}, [1, 2], {'results': [{'url': 'x'}, 'y']}):
            fake = FakeHttp()
            fake_call = fake.__call__

            def opener(req, timeout=0, body=body, fake=fake):
                if req.full_url.endswith('/search'):
                    fake.calls.append(('POST', '/search'))
                    return _Resp(json.dumps(body).encode())
                return opener_of(fake)(req, timeout)
            out = io.StringIO()
            with tempfile.TemporaryDirectory() as d:
                code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener), out_dir=Path(d), stdout=out)
            self.assertEqual(code, 1, (body, out.getvalue()))
            self.assertIn('STOP (error)', out.getvalue())

    def test_a_map_reply_that_is_not_a_list_of_strings_is_a_clean_stop(self):
        class Bad(FakeHttp):
            def __call__(self, req, timeout=0):
                if req.full_url.endswith('/map'):
                    self.calls.append(('POST', '/map'))
                    return io.BytesIO(json.dumps({'results': [{'u': 1}]}).encode())
                return super().__call__(req, timeout)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = run(['--run', '--category', 'bakeries'], tavily=C.Tavily('k', opener=opener_of(Bad(results=[{'url': 'https://a.co.il/x'}]))),
                       fetch=lambda u: (GOOD, {}, 0.4), out_dir=Path(d), stdout=out)
        self.assertEqual(code, 1, out.getvalue())


class _CutResp(_Resp):
    def read(self, *a):
        raise http.client.IncompleteRead(b'{"res', 100)


class TheSettleRules(Base):
    """Surviving mutations of the review of round 3 (M3, M4, M6, M14)."""

    def test_the_ledger_is_saved_after_the_reply_with_what_the_reply_says(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            g = C.SpendGuard(lambda: 0, led, now=at(2026, 12))
            g.charge(3)
            g.settle(3, 1)                                        # the map cost 1, not its worst case of 3
            self.assertEqual(json.loads(led.read_text())['months']['2026-12']['credits'], 1)

    def test_the_meters_growth_never_decreases(self):
        readings = iter([0, 10, 3, 3])
        g = C.SpendGuard(lambda: next(readings), None, now=at(2026, 12))
        g.charge(1)
        g.charge(1)                                               # the meter now reads 3: a reset, not a refund
        self.assertEqual(g.recorded(), 10)

    def test_a_negative_boolean_or_fractional_usage_credits_is_refused(self):
        for bad in (-1, True, 1.5, '2'):
            g = C.SpendGuard(lambda: 0, None, now=at(2026, 12))
            g.charge(3)
            with self.assertRaises(C.MeteringError, msg=repr(bad)):
                g.settle(3, bad)
            self.assertEqual(g.recorded(), 3, 'the reservation stays counted')

    def test_a_reply_that_costs_more_than_reserved_is_counted_in_full(self):
        g = C.SpendGuard(lambda: 0, None, now=at(2026, 12))
        g.charge(1)
        g.settle(1, 5)
        self.assertEqual(g.recorded(), 5)


class TheCategoryIsNotCompleteWhenMostPagesWereNotFetched(Base):
    """Review of #607, round 3, S1: one page of ten fetched and nine lost to DNS was written as a complete category."""

    def _collect(self, ok_hosts):
        fake = FakeHttp(results=[{'url': f'https://site{i}.co.il/'} for i in range(10)])

        def fetch(url):
            if C.host_of(url) in ok_hosts:
                return GOOD, {}, 0.4
            raise OSError('temporary DNS failure')
        return C.collect_category('cafes', tavily_with(fake), fetch=fetch)

    def test_one_page_of_ten_fetched_is_a_stop_with_a_partial_not_a_complete_category(self):
        with self.assertRaises(C.NothingFetched) as cm:
            self._collect({'site0.co.il'})
        self.assertEqual(len(cm.exception.partial['accepted']), 1)
        self.assertEqual(len(cm.exception.partial['rejected']), 9)

    def test_a_minority_of_failures_is_judged_normally(self):
        r = self._collect({f'site{i}.co.il' for i in range(1, 7)})
        self.assertEqual(len(r['accepted']), 5)


class TheSiteIsOneSpelling(Base):
    def test_trailing_dot_idn_and_the_m_and_www_prefixes_are_one_host(self):
        for a, b in (('https://example.co.il/', 'https://example.co.il./'),
                     ('https://xn--4dbrk0ce.co.il/', 'https://ישראל.co.il/'),
                     ('https://example.co.il/', 'https://m.example.co.il/'),
                     ('https://example.co.il/', 'https://WWW.Example.co.il:8443/x')):
            self.assertEqual(C.host_of(a), C.host_of(b), (a, b))

    def test_fetch_home_reports_the_final_url_after_redirects(self):
        def one_hop(req, timeout=0):
            if req.full_url == 'https://shop.co.il/':
                raise urllib.error.HTTPError(req.full_url, 301, 'Moved', {'Location': 'https://www.shop.co.il/he'}, None)
            return _Page(GOOD.encode())
        out = C.fetch_home('https://shop.co.il/', opener=one_hop,
                           resolver=resolver_of({'shop.co.il': ['93.184.216.34'], 'www.shop.co.il': ['93.184.216.34']}))
        self.assertEqual(out[3], 'https://www.shop.co.il/he')

    def test_a_candidate_that_redirects_to_a_denied_or_an_already_taken_host_is_rejected(self):
        results = [{'url': 'https://short.co.il/'}, {'url': 'https://other.co.il/'}, {'url': 'https://good.co.il/'},
                   {'url': 'https://again.co.il/'}]
        finals = {'short.co.il': 'https://www.facebook.com/page', 'other.co.il': 'https://tripadvisor.com/x',
                  'good.co.il': 'https://good.co.il/', 'again.co.il': 'https://m.good.co.il/menu'}
        fake = FakeHttp(results=results)
        r = C.collect_category('cafes', tavily_with(fake), fetch=lambda u: (GOOD, {}, 0.4, finals[C.host_of(u)]))
        self.assertEqual([a['url'] for a in r['accepted']], ['https://good.co.il'])
        reasons = ' | '.join(x['reason'] for x in r['rejected'])
        self.assertIn('redirected to https://www.facebook.com', reasons)
        self.assertIn('a site already taken', reasons)

    def test_the_redirect_loop_is_cut_by_the_total_deadline(self):
        ticks = iter([0, 1, 100, 100, 100])

        def opener(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 302, 'Found', {'Location': '/again'}, None)
        with self.assertRaises(TimeoutError):
            C.fetch_home('https://shop.co.il/', opener=opener, resolver=resolver_of({'shop.co.il': ['93.184.216.34']}),
                         clock=lambda: next(ticks))


class TheSurvivingMutationsOfRound4(Base):
    def test_a_site_reached_by_a_redirect_is_taken_for_the_later_candidates(self):
        results = [{'url': 'https://short.co.il/'}, {'url': 'https://target.co.il/menu'}]
        fake = FakeHttp(results=results)
        finals = {'short.co.il': 'https://target.co.il/', 'target.co.il': 'https://target.co.il/menu'}
        r = C.collect_category('cafes', tavily_with(fake), fetch=lambda u: (GOOD, {}, 0.4, finals[C.host_of(u)]))
        self.assertEqual([a['url'] for a in r['accepted']], ['https://target.co.il'])

    def test_the_map_and_the_accepted_row_use_the_final_site(self):
        fake = FakeHttp(results=[{'url': 'https://old.co.il/'}])
        r = C.collect_category('cafes', tavily_with(fake), fetch=lambda u: (GOOD, {}, 0.4, 'https://new.co.il/he'))
        self.assertEqual([a['url'] for a in r['accepted']], ['https://new.co.il'])

    def test_shared_address_space_and_other_non_global_ranges_are_refused(self):
        for ip in ('100.64.0.1', '192.0.0.170', '198.18.0.1', '240.0.0.1'):
            with self.assertRaises(C.UnsafeUrl, msg=ip):
                C.check_public_url('http://h.co.il/', resolver_of({'h.co.il': [ip]}))

    def test_every_redirect_status_is_followed_by_hand(self):
        table = {'shop.co.il': ['93.184.216.34']}
        for code in (301, 302, 303, 307, 308):
            def opener(req, timeout=0, code=code):
                if req.full_url == 'https://shop.co.il/':
                    raise urllib.error.HTTPError(req.full_url, code, 'R', {'Location': '/next'}, None)
                return _Page(GOOD.encode())
            out = C.fetch_home('https://shop.co.il/', opener=opener, resolver=resolver_of(table))
            self.assertEqual(out[3], 'https://shop.co.il/next', code)

    def test_a_bad_meter_last_in_the_ledger_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / C.LEDGER_NAME
            for bad in (-1, True, 'x', 1.5):
                led.write_text(json.dumps({'months': {'2026-12': {'credits': 3, 'meter_last': bad}}}))
                with self.assertRaises(C.MeteringError, msg=repr(bad)):
                    C.SpendGuard(lambda: 0, led, now=at(2026, 12))

    def test_the_half_way_boundary_of_fetched_pages(self):
        def collect(ok):
            fake = FakeHttp(results=[{'url': f'https://site{i}.co.il/'} for i in range(10)])

            def fetch(url):
                if C.host_of(url) in {f'site{i}.co.il' for i in range(ok)}:
                    return '<p>english only page</p>', {}, 0.4          # fetched, judged and rejected: no accepted site
                raise OSError('dns')
            return C.collect_category('cafes', tavily_with(fake), fetch=fetch)
        r = collect(5)                                                 # 5 of 10 fetched: exactly half is still a judgement
        self.assertEqual(len(r['rejected']), 10)
        with self.assertRaises(C.NothingFetched):
            collect(4)

    def test_localhost_is_never_a_candidate(self):
        for u in ('http://localhost/', 'https://localhost:8080/x'):
            self.assertTrue(C.is_denied(u), u)


class TheAcceptance(Base):
    PAGES = [f'https://x.co.il/p{i}' for i in range(4)]

    def judge(self, html=GOOD, headers=None, seconds=0.5, pages=PAGES, url='https://x.co.il'):
        return C.judge_page(url, html, headers or {}, seconds, pages)

    def test_a_good_site_is_accepted_with_its_evidence(self):
        row, why = self.judge()
        self.assertEqual(why, '')
        self.assertEqual((row['business'], row['phone'], row['pages']), ('פטוש', '04-8507061', 4))
        self.assertIn('רחוב הנמל 12', row['address'])

    def test_each_condition_rejects_with_its_own_reason(self):
        cases = {
            'no Hebrew': self.judge(html='<p>' + 'hello world ' * 40 + '052-1234567</p>'),
            'no phone or address': self.judge(html=f'<p>{HE}</p>'),
            'wix': self.judge(html=GOOD + '<img src="https://static.wixstatic.com/a.png">'),
            'wix header': self.judge(headers={'X-Wix-Request-Id': '1'}),
            'two pages': self.judge(pages=self.PAGES[:2]),
            'slow': self.judge(seconds=5.0),
            'chain': self.judge(html=GOOD.replace('</body>', ' 14 סניפים ברחבי הארץ</body>')),
        }
        for name, (row, why) in cases.items():
            self.assertIsNone(row, name)
            self.assertTrue(why, name)
        self.assertIn('Wix', cases['wix'][1])
        self.assertIn('chain', cases['chain'][1])

    def test_assets_and_feeds_are_not_pages(self):
        row, why = self.judge(pages=['https://x.co.il/a.png', 'https://x.co.il/feed', 'https://x.co.il/s.css', 'https://x.co.il/a'])
        self.assertIsNone(row)

    def test_directories_and_ip_hosts_are_not_candidates(self):
        for u in ('https://ontopo.com/he/il/haifa', 'https://www.rol.co.il/x', 'http://10.0.0.1/', 'https://m.facebook.com/x'):
            self.assertTrue(C.is_denied(u), u)
        self.assertIsNone(C.is_denied('https://fattoush.co.il'))

    def test_the_categories_are_the_closed_list_of_32(self):
        self.assertEqual(len(CATEGORIES), 32)


if __name__ == '__main__':
    unittest.main()
