"""A2 1.1 live search (Gemini grounding): the money, on REAL PostgreSQL.

Real migrations (037 included), the real intake ReservationService (reserve -> claim -> EXECUTING -> settle), the real
search.live() and its Ledger. The only double is the HTTP transport to Gemini: no network, no paid call. Skipped,
reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL); intake-budget-pg fails a skipped test.

The owner's small capped spend (inbox/011 order 4, 2026-12-04): $0.50 a run (spec 3.1), $5 a UTC calendar month for all
of A2 live search, recorded before every call, the monthly total read from the database. A vertical researched once is
reused for 30 days: the second customer costs $0."""
from __future__ import annotations

import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

from omni_prod.a2 import search as S
from omni_prod.intake import budget as B
from omni_prod.intake import reservation_worker as RW
from omni_prod.intelligence import prices as P

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv('M4D2_DATABASE_URL', '').strip()
ENV = {'OMNI_A2_LIVE': 'on', 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1',
       'GEMINI_API_KEY': 'test-only-not-a-key'}
DESCRIPTION = 'האטליז של סבא שמעון ברחובות, טלפון 0504000162'


class Gemini:
    """Gemini's generateContent behind the transport seam: 12 grounded sites per tier, one made-up site, usage."""

    def __init__(self, test=None, *, fail=False):
        self.bodies, self.test, self.fail = [], test, fail
        self.executing_at_send = []

    def __call__(self, model, body, api_key):
        self.bodies.append(json.dumps(body, ensure_ascii=False))
        if self.test is not None:                     # what the ledger held at the moment of the call
            self.executing_at_send.append(self.test.states())
        if self.fail:
            raise TimeoutError('read timed out')
        n = len(self.bodies)
        urls = [f'https://site{i}.tier{n}.example.com/' for i in range(12)] + ['https://from-memory.invalid/']
        return {'candidates': [{'content': {'parts': [{'text': '\n'.join(urls)}]},
                                'groundingMetadata': {'webSearchQueries': ['a', 'b'],
                                                      'groundingChunks': [{'web': {
                                                          'uri': 'https://vertexaisearch.cloud.google.com/r/1',
                                                          'title': f'tier{n}.example.com'}}]}}],
                'usageMetadata': {'promptTokenCount': 1200, 'toolUsePromptTokenCount': 3000,
                                  'candidatesTokenCount': 400, 'thoughtsTokenCount': 100}}


class PG(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DATABASE_URL:
            raise unittest.SkipTest('BLOCKED: M4D2_DATABASE_URL (real PostgreSQL) not configured')
        try:
            import psycopg
            cls.admin = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
        except Exception as exc:
            raise unittest.SkipTest(f'BLOCKED: PostgreSQL unreachable ({type(exc).__name__})')
        from omni_prod.db import DatabasePool
        from omni_prod.migration_runner import apply_migrations
        from omni_prod.migrations import discover_migrations
        cls.dbname = f'a2l_{uuid.uuid4().hex[:10]}'
        cls.admin.execute(f'CREATE DATABASE {cls.dbname}')
        cls.url = DATABASE_URL.rsplit('/', 1)[0] + '/' + cls.dbname
        with psycopg.connect(cls.url) as conn:
            apply_migrations(conn, discover_migrations(ROOT / 'infra' / 'postgres'))
        cls.pool = DatabasePool(cls.url, max_size=10, timeout_seconds=30)
        cls.svc = B.ReservationService(cls.pool)

    @classmethod
    def tearDownClass(cls):
        cls.pool.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS {cls.dbname} WITH (FORCE)')
        cls.admin.close()

    def setUp(self):
        patcher = mock.patch.dict(os.environ, ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.vertical = 'v' + uuid.uuid4().hex[:10]        # each test its own vertical: no cache shared by accident
        self.now = datetime.now(timezone.utc)

    # -- helpers --------------------------------------------------------------------------------------------------
    def sql(self, q, args=()):
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.execute(q, args)
            return cur.fetchall() if cur.description else []

    def run_live(self, transport, *, now=None, env=None, description=DESCRIPTION, city='Rehovot'):
        at = now or self.now
        return S.live(vertical=self.vertical, category='retail', audience='public', style='warm',
                      description=description, city=city, reservations=self.svc, transport=transport,
                      env={**ENV, **(env or {})}, clock=lambda: at)

    def future(self, years: int) -> datetime:
        """Noon on the 2nd of this month, `years` ahead: a month no other test spends in."""
        return datetime(self.now.year + years, self.now.month, 2, 12, tzinfo=timezone.utc)

    def key(self):
        return S.cache_key_for(self.vertical, 'retail', 'Rehovot')

    def rows(self):
        return self.sql("SELECT id, state, cost_state, actual_usd, quoted_usd FROM intake_reservations "
                        "WHERE quote->>'cache_key' = %s ORDER BY reserved_at", (self.key(),))

    def states(self):
        return [r[1] for r in self.rows()]

    def seed(self, month: str, project: str, amount: str, *, settle: bool):
        """Spend already in the ledger, written by another ReservationService (another process, another day)."""
        other = B.ReservationService(self.pool)
        r = other.reserve(idempotency_key=f'seed:{uuid.uuid4().hex}', account_id='a2-live', project_id=project,
                          quote_=B.Quote(Decimal(amount), {'task': 'a2_grounding', 'seed': True}),
                          caps=B.Caps(project_usd=Decimal('100'), campaign_usd=Decimal('100')), lane=B.CAMPAIGN,
                          campaign_id=month, payload={'task': 'a2_grounding'})
        if settle:
            c = other.claim(r.id, worker_id='seed')
            other.mark_executing(c)
            other.settle(c, cost_state=B.ESTIMATED, actual_usd=Decimal(amount), provider='gemini', model='seed')
        return r.id

    # -- charge before the call --------------------------------------------------------------------------------------
    def test_every_call_is_reserved_and_executing_before_it_is_sent_and_settled_after(self):
        g = Gemini(self)
        run = self.run_live(g)
        self.assertEqual((run.calls, run.cached), (3, False))
        # at each send, that tier's reservation was already committed as EXECUTING (the earlier ones SETTLED)
        self.assertEqual(g.executing_at_send, [['EXECUTING'], ['SETTLED', 'EXECUTING'],
                                               ['SETTLED', 'SETTLED', 'EXECUTING']])
        rows = self.rows()
        self.assertEqual([(r[1], r[2]) for r in rows], [('SETTLED', 'ESTIMATED')] * 3)
        per_call = (Decimal(4200) * Decimal('0.30') + Decimal(500) * Decimal('2.50')) / 10 ** 6 + 2 * Decimal('0.014')
        self.assertEqual([r[3] for r in rows], [per_call] * 3)
        month = f'campaign:a2-live-{self.now:%Y-%m}'
        scopes = self.sql('SELECT DISTINCT s.scope, s.cap_usd FROM intake_reservation_scopes s JOIN intake_reservations '
                          "r ON r.id = s.reservation_id WHERE r.quote->>'cache_key' = %s ORDER BY 1", (self.key(),))
        run_scope = f'campaign-test:a2-live-{self.now:%Y-%m}:a2-live:run-{self.key()}-{self.now:%Y%m%d}'
        self.assertEqual(dict(scopes), {month: Decimal('5.00000000'), run_scope: Decimal('0.50000000')})
        doc = run.search_run
        self.assertEqual(doc['coverage'], {'tier1': 12, 'tier2': 12, 'tier3': 12, 'status': 'ok'})
        self.assertEqual({c['source'] for c in doc['candidates']}, {'gemini_grounding'})
        self.assertNotIn('from-memory.invalid', json.dumps(doc))
        undelivered = self.sql("SELECT count(*) FROM intake_outbox o JOIN intake_reservations r ON r.id = o.reservation_id "
                               "WHERE r.quote->>'cache_key' = %s AND o.enqueued_at IS NULL", (self.key(),))
        self.assertEqual(undelivered, [(0,)])          # never left for the relay, never listed by the deploy gate

    def test_the_customers_words_are_never_sent_and_never_stored(self):
        g = Gemini()
        run = self.run_live(g)
        stored = json.dumps(self.sql('SELECT r.quote, r.result, o.payload FROM intake_reservations r JOIN intake_outbox o '
                                     "ON o.reservation_id = r.id WHERE r.quote->>'cache_key' = %s", (self.key(),)),
                            ensure_ascii=False, default=str)
        stored += json.dumps(self.sql('SELECT e.detail FROM intake_reservation_events e JOIN intake_reservations r ON '
                                      "r.id = e.reservation_id WHERE r.quote->>'cache_key' = %s", (self.key(),)),
                             ensure_ascii=False, default=str)
        for word in ('שמעון', '0504000162', 'ברחובות'):
            self.assertNotIn(word, stored)
            self.assertNotIn(word, ' '.join(g.bodies))
            self.assertNotIn(word, json.dumps(run.search_run, ensure_ascii=False))
        self.assertEqual(len(run.search_run['inputs']['description_sha256']), 64)

    # -- the per-vertical cache --------------------------------------------------------------------------------------
    def test_a_second_customer_in_the_same_vertical_costs_nothing(self):
        self.run_live(Gemini())
        month_before = S.Ledger(self.svc).month_counted(self.now)
        rows_before = len(self.rows())
        g2 = Gemini()
        second = self.run_live(g2, description='אטליז אחר לגמרי, של לקוח אחר')
        self.assertEqual((second.calls, second.cached, g2.bodies), (0, True, []))
        self.assertEqual(S.Ledger(self.svc).month_counted(self.now), month_before)
        self.assertEqual(len(self.rows()), rows_before)
        self.assertEqual(second.search_run['coverage']['status'], 'ok')

    def test_the_cache_lasts_thirty_days_and_no_longer(self):
        self.run_live(Gemini())
        g29 = Gemini()
        self.assertTrue(self.run_live(g29, now=self.now + timedelta(days=29)).cached)
        g31 = Gemini()
        later = self.run_live(g31, now=self.now + timedelta(days=31))
        self.assertEqual((later.cached, later.calls), (False, 3))

    def test_a_run_that_did_not_answer_every_tier_is_not_reused(self):
        with self.assertRaises(S.LiveSearchFailed):
            self.run_live(Gemini(fail=True))
        with self.assertRaises(S.LiveSearchRefused) as caught:      # the same day: never retried, never cached
            self.run_live(Gemini())
        self.assertEqual(caught.exception.code, 'rate_limited')
        self.assertIsNone(S.Ledger(self.svc).cached(self.key(), self.now))

    # -- the caps ---------------------------------------------------------------------------------------------------
    def test_the_run_cap_refuses_the_call_before_it_is_sent(self):
        month = f'a2-live-{self.now:%Y-%m}'
        self.seed(month, f'run-{self.key()}-{self.now:%Y%m%d}', '0.45', settle=True)    # this run already spent $0.45
        g = Gemini()
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.run_live(g)
        self.assertEqual(caught.exception.code, 'budget_run')
        self.assertEqual(g.bodies, [])
        self.assertEqual(self.states(), [])

    def test_the_month_cap_counts_every_run_of_this_month_from_the_database(self):
        at = self.future(1)                 # a month no other test spends in
        self.seed(f'a2-live-{at:%Y-%m}', 'run-someone-else', '4.95', settle=True)
        g = Gemini()
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.run_live(g, now=at)
        self.assertEqual(caught.exception.code, 'budget_month')
        self.assertEqual(g.bodies, [])

    def test_a_call_in_flight_counts_against_the_month_at_its_full_quote(self):
        at = self.future(2)
        self.seed(f'a2-live-{at:%Y-%m}', 'run-in-flight', '4.95', settle=False)       # reserved, not settled
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.run_live(Gemini(), now=at)
        self.assertEqual(caught.exception.code, 'budget_month')

    def test_last_months_spend_does_not_count_this_month(self):
        at = datetime(self.now.year + 3, 3, 2, 12, tzinfo=timezone.utc)
        self.seed(f'a2-live-{at.year}-02', 'run-last-month', '4.99', settle=True)
        run = self.run_live(Gemini(), now=at)
        self.assertEqual(run.calls, 3)
        self.assertEqual(run.month_id, f'a2-live-{at.year}-03')

    def test_a_failed_call_keeps_its_quote_held(self):
        at = self.future(4)
        with self.assertRaises(S.LiveSearchFailed):
            self.run_live(Gemini(fail=True), now=at)
        rows = self.rows()
        self.assertEqual([(r[1], r[2], r[3]) for r in rows], [('UNKNOWN', 'UNKNOWN', None)])
        self.assertEqual(S.Ledger(self.svc).month_counted(at), rows[0][4])

    # -- the caps are hard against HEADROOM x the estimate; a larger overrun is recorded and stops the next call --------
    def ledger_call(self, at, run_key, tier, transport):
        prompt = S.prompt_for(tier, vertical=self.vertical, category='retail', city='Rehovot')
        quote = S.quote_call(prompt, model=S.DEFAULT_MODEL, cache_key=self.key(), tier=tier, when=at)
        return S.Ledger(self.svc, clock=lambda: at).call(run_key=run_key, tier=tier, quote=quote, now=at,
                                                        send=transport, model=S.DEFAULT_MODEL), quote

    @staticmethod
    def answer(*, queries, tool_tokens):
        body = Gemini()('m', {}, 'k')
        body['candidates'][0]['groundingMetadata']['webSearchQueries'] = [f'q{i}' for i in range(queries)]
        body['usageMetadata']['toolUsePromptTokenCount'] = tool_tokens
        return body

    def month_room(self, at, quote):
        """Seed the month so that exactly HEADROOM x the estimate still fits under $5."""
        held = (quote.amount_usd * 2).quantize(B.Q, rounding=B.ROUND_CEILING)
        self.seed(f'a2-live-{at:%Y-%m}', 'run-earlier', str(Decimal('5') - held), settle=True)
        return held

    def test_a_call_whose_headroom_does_not_fit_under_the_month_cap_is_refused(self):
        at = self.future(10)
        self.seed(f'a2-live-{at:%Y-%m}', 'run-earlier', '4.90', settle=True)   # the probe: $4.90 in the month
        g = Gemini()
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.run_live(g, now=at)        # the estimate (~$0.08) fits under $5, twice the estimate (~$0.16) does not
        self.assertEqual((caught.exception.code, g.bodies, self.rows()), ('budget_month', [], []))

    def test_an_overrun_within_the_headroom_stays_under_the_cap(self):
        at = self.future(5)
        prompt = S.prompt_for(1, vertical=self.vertical, category='retail', city='Rehovot')
        quote = S.quote_call(prompt, model=S.DEFAULT_MODEL, cache_key=self.key(), tier=1, when=at)
        self.month_room(at, quote)
        # 10 searches and 3000 tool tokens: about 1.8x the estimate's tokens-and-fee mix, above the estimate's 5 searches
        reply = self.answer(queries=10, tool_tokens=3000)
        (result, sent), _ = self.ledger_call(at, f'run-{uuid.uuid4().hex[:8]}', 1, lambda: reply)
        self.assertTrue(sent)
        actual = self.sql("SELECT actual_usd FROM intake_reservations WHERE quote->>'cache_key' = %s", (self.key(),))[0][0]
        self.assertTrue(quote.amount_usd < actual <= quote.amount_usd * S.HEADROOM, (quote.amount_usd, actual))
        self.assertLessEqual(S.Ledger(self.svc).month_counted(at), S.MONTH_CAP_USD)

    def test_an_overrun_beyond_the_headroom_is_recorded_and_blocks_the_next_call(self):
        at = self.future(6)
        prompt = S.prompt_for(1, vertical=self.vertical, category='retail', city='Rehovot')
        quote = S.quote_call(prompt, model=S.DEFAULT_MODEL, cache_key=self.key(), tier=1, when=at)
        self.month_room(at, quote)
        run_key = f'run-{uuid.uuid4().hex[:8]}'
        reply = self.answer(queries=40, tool_tokens=200_000)           # the probe: 40 searches and 200k tool tokens
        (_, sent), _ = self.ledger_call(at, run_key, 1, lambda: reply)
        self.assertTrue(sent)
        self.assertGreater(S.Ledger(self.svc).month_counted(at), S.MONTH_CAP_USD)      # recorded, not hidden
        rid = self.sql("SELECT id FROM intake_reservations WHERE quote->>'cache_key' = %s", (self.key(),))[0][0]
        loss = self.sql('SELECT cause, overrun_usd FROM company_loss_events WHERE reservation_id = %s', (rid,))
        self.assertEqual([r[0] for r in loss], ['metered_overrun'])
        later = Gemini()
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.ledger_call(at, f'run-{uuid.uuid4().hex[:8]}', 2, lambda: later('m', {}, 'k'))   # another run: only the month stops it
        self.assertEqual(caught.exception.code, 'budget_month')
        self.assertEqual(later.bodies, [])

    # -- a bad answer or an expired lease is LiveSearchFailed, the money stays held ---------------------------------
    def test_a_malformed_usage_block_is_a_failed_call_with_the_quote_held(self):
        for n, bad in enumerate(({'usageMetadata': 'oops'}, {'usageMetadata': {'promptTokenCount': 5,
                                                                              'candidatesTokenCount': 5,
                                                                              'toolUsePromptTokenCount': 'x'}})):
            with self.subTest(n=n):
                self.vertical = 'v' + uuid.uuid4().hex[:10]
                at = self.future(7 + n)
                reply = {**self.answer(queries=2, tool_tokens=1), **bad}
                with self.assertRaises(S.LiveSearchFailed):
                    self.ledger_call(at, f'run-{uuid.uuid4().hex[:8]}', 1, lambda: reply)
                rows = self.rows()
                self.assertEqual([(r[1], r[2], r[3]) for r in rows], [('UNKNOWN', 'UNKNOWN', None)])

    def test_a_negative_or_non_integer_count_is_a_failed_call_with_the_quote_held(self):
        """A negative count used to lower the recorded cost or escape the settle as ValueError (review of #658, N1)."""
        cases = ({'promptTokenCount': -5}, {'toolUsePromptTokenCount': -3000}, {'promptTokenCount': True},
                 {'promptTokenCount': -10 ** 12, 'toolUsePromptTokenCount': 10 ** 12 + 5})
        for n, bad in enumerate(cases):
            with self.subTest(bad=bad):
                self.vertical = 'v' + uuid.uuid4().hex[:10]
                at = self.future(20 + n)
                reply = self.answer(queries=2, tool_tokens=1)
                reply['usageMetadata'] = {**reply['usageMetadata'], **bad}
                with self.assertRaises(S.LiveSearchFailed):
                    self.ledger_call(at, f'run-{uuid.uuid4().hex[:8]}', 1, lambda: reply)
                rows = self.rows()
                self.assertEqual([(r[1], r[2], r[3]) for r in rows], [('UNKNOWN', 'UNKNOWN', None)])

    def test_a_search_fee_that_cannot_be_counted_is_never_settled_as_zero(self):
        """webSearchQueries that is not a list is a failed call; sources without queries settle with the cost UNKNOWN
        (the quote stays held). Neither settles an estimate that leaves out the $0.014 per query."""
        def reply(queries):
            r = self.answer(queries=2, tool_tokens=1)
            if queries == 'missing':
                del r['candidates'][0]['groundingMetadata']['webSearchQueries']
            else:
                r['candidates'][0]['groundingMetadata']['webSearchQueries'] = queries
            return r
        for n, queries in enumerate(('abc', {'a': 1})):
            with self.subTest(queries=queries):
                self.vertical = 'v' + uuid.uuid4().hex[:10]
                with self.assertRaises(S.LiveSearchFailed):
                    self.ledger_call(self.future(40 + n), f'run-{uuid.uuid4().hex[:8]}', 1, lambda q=queries: reply(q))
                self.assertEqual([(r[1], r[2], r[3]) for r in self.rows()], [('UNKNOWN', 'UNKNOWN', None)])
        for n, queries in enumerate(('missing',)):
            with self.subTest(queries=queries):
                self.vertical = 'v' + uuid.uuid4().hex[:10]
                self.ledger_call(self.future(50 + n), f'run-{uuid.uuid4().hex[:8]}', 1, lambda q=queries: reply(q))
                self.assertEqual([(r[1], r[2], r[3]) for r in self.rows()], [('UNKNOWN', 'UNKNOWN', None)])

    def test_a_search_that_left_other_marks_but_no_query_is_never_settled_as_zero_fee(self):
        """No webSearchQueries and no sources, yet a search entry point, supports, a malformed chunks value or
        tool-use tokens show that a search ran: the cost stays UNKNOWN, never an ESTIMATED one without the fee."""
        def reply(meta, tool):
            r = self.answer(queries=0, tool_tokens=tool)
            r['candidates'][0]['groundingMetadata'] = meta
            return r
        shapes = ({'searchEntryPoint': {'renderedContent': 'x'}}, {'groundingChunks': 0}, {})
        for n, meta in enumerate(shapes):
            with self.subTest(meta=meta):
                self.vertical = 'v' + uuid.uuid4().hex[:10]
                tool = 900 if meta == {} else 0
                self.ledger_call(self.future(60 + n), f'run-{uuid.uuid4().hex[:8]}', 1, lambda m=meta, t=tool: reply(m, t))
                rows = self.rows()
                self.assertEqual([(r[1], r[2], r[3]) for r in rows], [('UNKNOWN', 'UNKNOWN', None)])
                self.assertNotIn('ESTIMATED', [r[2] for r in rows])
        self.vertical = 'v' + uuid.uuid4().hex[:10]                  # nothing at all: no search ran, ESTIMATED, no fee
        self.ledger_call(self.future(70), f'run-{uuid.uuid4().hex[:8]}', 1, lambda: reply({}, 0))
        self.assertEqual([r[2] for r in self.rows()], ['ESTIMATED'])

    def test_a_lease_that_expired_during_the_call_is_a_failed_call_not_a_stale_claim(self):
        at = self.future(9)

        def reconciled_meanwhile():
            self.sql("UPDATE intake_reservations SET state = 'UNKNOWN', cost_state = 'UNKNOWN', "
                     "failure_reason = 'lease expired' WHERE quote->>'cache_key' = %s", (self.key(),))
            return self.answer(queries=2, tool_tokens=1)
        with self.assertRaises(S.LiveSearchFailed):
            self.ledger_call(at, f'run-{uuid.uuid4().hex[:8]}', 1, reconciled_meanwhile)
        self.assertEqual(self.states(), ['UNKNOWN'])

    # -- no call without a known price, a key and the spend switch ---------------------------------------------------
    def test_an_unknown_model_price_means_no_call_and_no_reservation(self):
        g = Gemini()
        with self.assertRaises(S.LiveSearchRefused) as caught:
            self.run_live(g, env={'OMNI_A2_LIVE_MODEL': 'gemini-not-in-the-price-table'})
        self.assertEqual((caught.exception.code, g.bodies, self.rows()), ('price_unknown', [], []))

    def test_an_unknown_grounding_fee_means_no_call_and_no_reservation(self):
        without = tuple(r for r in P.SCHEDULE if r.model != S.GROUNDING_PRICE)
        g = Gemini()
        with mock.patch.object(P.price_at, '__defaults__', (None, without)):
            with self.assertRaises(S.LiveSearchRefused) as caught:
                self.run_live(g)
        self.assertEqual((caught.exception.code, g.bodies, self.rows()), ('price_unknown', [], []))

    def test_the_spend_switch_and_the_key_are_asked_before_any_reservation(self):
        for env, code in (({'OMNI_ZERO_COST_MODE': '1'}, 'spend_disabled'), ({'GEMINI_API_KEY': ''}, 'no_key')):
            g = Gemini()
            with self.assertRaises(S.LiveSearchRefused) as caught:
                self.run_live(g, env=env)
            self.assertEqual((caught.exception.code, g.bodies, self.rows()), (code, [], []))

    def test_a_stray_delivery_to_the_intake_worker_is_released_without_a_call(self):
        prompt = S.prompt_for(1, vertical=self.vertical, category='retail', city=None)
        quote = S.quote_call(prompt, model='gemini-3.5-flash-lite', cache_key=self.key(), tier=1, when=self.now)
        r = self.svc.reserve(idempotency_key=f'stray:{uuid.uuid4().hex}', account_id='a2-live', project_id='run-stray',
                             quote_=quote, caps=B.Caps(project_usd=S.RUN_CAP_USD, campaign_usd=S.MONTH_CAP_USD),
                             lane=B.CAMPAIGN, campaign_id=f'a2-live-{self.now:%Y-%m}',
                             payload={'task': 'a2_grounding', 'tier': 1, 'cache_key': self.key()})

        def no_gateway(*_a, **_k):
            raise AssertionError('the intake worker built a gateway for an A2 reservation')
        out = RW.execute_reservation(self.pool, r.id, gateway_factory=no_gateway)
        self.assertEqual(out['state'], B.RELEASED)
        self.assertEqual(self.svc.get(r.id).state, B.RELEASED)


if __name__ == '__main__':
    unittest.main()
