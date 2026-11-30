"""Warehouse 120 (owner 2026-11-29: the frozen corpus; 2026-11-30: at most $5 per UTC calendar month): the collector's spend cap is code.
The Tavily class is the REAL one, driven through an injected opener (the HTTP seam); nothing here reaches the network."""
import importlib.util
import io
import json
import tempfile
import unittest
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


class FakeHttp:
    """The opener of Tavily: GET /usage reports calls made * credits; POST /search and /map cost what they cost."""
    def __init__(self, results=None, map_pages=4, usage_body=None, external=0):
        self.calls, self.credits, self.results, self.map_pages = [], external, results or [], map_pages
        self.usage_body = usage_body

    def __call__(self, req, timeout=0):
        path = req.full_url.removeprefix(C.TAVILY)
        self.calls.append((req.get_method(), path))
        if path == '/usage':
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


class TheCap(unittest.TestCase):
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


class TheMonthlyBudget(unittest.TestCase):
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
            code = C.run(['--run', '--category', 'bakeries'], tavily=t, fetch=lambda u: (GOOD, {}, 0.4),
                         out_dir=Path(d), stdout=out)
        self.assertEqual(code, 3)
        self.assertIn('STOP (budget)', out.getvalue())
        self.assertIn('ask the owner for more budget', out.getvalue())
        self.assertEqual([c for c in fake.calls if c[1] != '/usage'], [], 'no paid call after the budget is used up')


class TheRun(unittest.TestCase):
    def test_dry_run_touches_no_network_and_reads_no_key(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = C.run([], environ={}, out_dir=Path(d), stdout=out, tavily=None)
        self.assertEqual(code, 0)
        self.assertIn('DRY RUN', out.getvalue())

    def test_a_paid_run_without_a_key_is_refused(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(C.run(['--run'], environ={}, out_dir=Path(d), stdout=out), 2)
        self.assertIn('REFUSED', out.getvalue())

    def test_an_unknown_category_is_loud(self):
        self.assertEqual(C.run(['--category', 'nope'], stdout=io.StringIO()), 2)

    def test_a_run_stops_at_the_cap_and_writes_the_ledger(self):
        fake = FakeHttp(results=[{'url': 'https://a.co.il/x'}, {'url': 'https://b.co.il'}, {'url': 'https://c.co.il'}])
        t = C.Tavily('k', opener=opener_of(fake))
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            code = C.run(['--run', '--cap-usd', '0.08', '--category', 'bakeries', '--category', 'cafes'], tavily=t,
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


class TheAcceptance(unittest.TestCase):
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
