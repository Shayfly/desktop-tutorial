"""The owner's picture reviewer (2026-12-21, "מאשר אפשרות א"): ONE vision look at the playtest's three pictures, owner's account only, a cap of 0.30 USD a build,
information only. EVERY model here is a fake: no call leaves the process, no money is spent (what a live call says, and the rate of false findings, are not measured here)."""
import json
import os
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from tests.fake_modules import fake_modules
from omni_prod.game_free import builder as B, flag as F, playtest_review as R
from omni_prod.intelligence import task_policy
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

JPEG = b'\xff\xd8\xff\xe0' + b'x' * 40
SHOTS = {'open': JPEG, 'sideways': JPEG + b'1', 'after_taps': JPEG + b'2'}
GOOD = {'findings': [{'kind': 'cut_off_character', 'picture': 'sideways', 'problem': 'the fighter is cut by the right edge', 'certainty': 'sure'}],
        'not_sure': [{'kind': 'not_on_floor', 'picture': 'open', 'note': 'the floor is dark'}]}


class FakeModel:
    """A gateway double: answers in order, records what it was sent, reports tokens and a model like a provider gateway."""
    accepts_task_tag = True

    def __init__(self, *answers, model='gemini-3.8-flash', tokens=(6000, 800)):
        self.answers, self.calls, self.model, self.tokens = list(answers), [], model, tokens
        self.last_usage = None

    def complete_json(self, **kw):
        self.calls.append(kw)
        self.last_usage = SimpleNamespace(model=self.model, input_tokens=self.tokens[0], output_tokens=self.tokens[1])
        out = self.answers.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


class FakeJournal:
    """The submission journal of providers.image_provider as a durable double: rows survive the reviewer (a process that crashed), the count and the write are one step."""
    durable = True

    def __init__(self, fail=None):
        self.rows, self.fail, self.seen_by_the_call = {}, fail, []

    def begin_capped(self, key, *, provider, prefix, cap):
        from omni_prod.providers.image_provider import SubmissionCapReached, SubmissionRecord
        if self.fail:
            raise self.fail
        if key in self.rows:
            return SubmissionRecord(key, provider, 'INTENT', None, True)
        if sum(1 for k in self.rows if k.startswith(prefix)) >= cap:
            raise SubmissionCapReached(f'{cap} submissions of {prefix!r}')
        self.rows[key] = provider
        return SubmissionRecord(key, provider, 'INTENT', None, False)


class TheReview(unittest.TestCase):
    def reviewer(self, *answers, **kw):
        gw = FakeModel(*answers, **{k: kw.pop(k) for k in ('model', 'tokens') if k in kw})
        kw.setdefault('journal', FakeJournal())
        kw.setdefault('build_id', 'bld_t')
        return R.PlaytestReviewer(gw, request_text='a fighting game', today=date(2026, 12, 21), **kw), gw

    def test_one_call_carries_the_three_pictures_and_what_to_check_and_the_answer_is_information(self):
        rv, gw = self.reviewer(GOOD)
        out = rv.review(SHOTS)
        self.assertEqual(out['status'], 'REVIEWED')
        self.assertEqual(len(gw.calls), 1)
        call = gw.calls[0]
        self.assertEqual(call['task'], 'game_playtest')
        self.assertEqual(call['images'], (JPEG, JPEG + b'1', JPEG + b'2'))
        for word in R.KINDS + ('not_sure', 'open', 'sideways', 'after_taps'):         # the prompt says what to check, by name, and where doubt goes
            self.assertIn(word, call['system'] + call['user'])
        self.assertIn('do NOT put it in "findings"', call['system'])               # the doubt goes in not_sure, never in the findings
        self.assertEqual(out['findings'][0]['kind'], 'cut_off_character')
        self.assertEqual(out['not_sure'][0]['kind'], 'not_on_floor')
        self.assertTrue(out['information_only'])
        self.assertFalse(out['corrected'])

    def test_the_cost_is_metered_from_tokens_and_the_price_schedule_of_that_day(self):
        rv, _ = self.reviewer(GOOD)
        out = rv.review(SHOTS)
        # 6000 x 0.75/M + 800 x 3.75/M = 0.0045 + 0.003 = 0.0075
        self.assertEqual(Decimal(out['calls'][0]['usd']), Decimal('0.0075'))
        self.assertEqual(out['calls'][0]['model'], 'gemini-3.8-flash')
        self.assertEqual(out['spent_usd'], '0.0075')
        later = R.PlaytestReviewer(FakeModel(GOOD), today=date(2027, 1, 1), journal=FakeJournal(), build_id='bld_t')              # the announced price rise of 2027-01-01 is the schedule's, not this module's
        self.assertEqual(Decimal(later.review(SHOTS)['calls'][0]['usd']), Decimal('0.015'))

    def test_a_call_that_cannot_be_metered_costs_the_estimate_never_zero(self):
        rv, _ = self.reviewer(GOOD, model='a-model-with-no-price-row')
        out = rv.review(SHOTS)
        self.assertEqual(Decimal(out['calls'][0]['usd']), R.CALL_ESTIMATE_USD)
        self.assertIn('estimate', out['calls'][0]['basis'])

    def test_the_cap_is_checked_before_every_call_against_the_running_total_and_stops_only_the_review(self):
        rv, gw = self.reviewer(*[GOOD] * 10, tokens=(2_000_000, 0))                    # each call is metered at 1.50 USD: far over the cap
        first = rv.review(SHOTS)
        self.assertEqual(first['status'], 'REVIEWED')
        self.assertGreater(rv.spent, rv.cap)
        second = rv.review(SHOTS)
        self.assertEqual(second['status'], 'STOPPED')
        self.assertIn('cap', second['reason'])
        self.assertEqual(len(gw.calls), 1, 'a stopped review makes no call')
        self.assertEqual(R.REVIEW_CAP_USD, Decimal('0.30'))

    def test_the_cap_holds_in_small_steps_too(self):
        rv, gw = self.reviewer(*[GOOD] * 80, tokens=(10_000, 1_000))                    # 0.0112 a call
        n = 0
        while rv.review(SHOTS)['status'] == 'REVIEWED':
            n += 1
            self.assertLess(n, 30)
        self.assertLessEqual(rv.spent, rv.cap)
        self.assertGreater(n, 5)

    def test_an_answer_of_the_wrong_shape_is_corrected_once_and_only_once(self):
        rv, gw = self.reviewer({'findings': 'none'}, GOOD)
        out = rv.review(SHOTS)
        self.assertEqual(out['status'], 'REVIEWED')
        self.assertTrue(out['corrected'])
        self.assertEqual(len(gw.calls), 2)
        self.assertIn('not what was asked for', gw.calls[1]['user'])
        rv, gw = self.reviewer({'findings': 'none'}, {'findings': []}, GOOD)           # wrong twice: no third call
        out = rv.review(SHOTS)
        self.assertEqual(out['status'], 'INVALID_ANSWER')
        self.assertEqual(len(gw.calls), 2)
        self.assertEqual(out['findings'] if 'findings' in out else [], [])

    def test_an_unknown_kind_or_picture_is_a_wrong_shape_not_a_finding(self):
        bad_kind = {'findings': [{'kind': 'ugly', 'picture': 'open', 'problem': 'p', 'certainty': 'sure'}], 'not_sure': []}
        bad_pic = {'findings': [{'kind': 'blank_screen', 'picture': 'other', 'problem': 'p', 'certainty': 'sure'}], 'not_sure': []}
        for bad in (bad_kind, bad_pic, [], 'text'):
            rv, gw = self.reviewer(bad, bad)
            out = rv.review(SHOTS)
            self.assertEqual(out['status'], 'INVALID_ANSWER', bad)
            self.assertNotIn('findings', out)

    def test_a_model_that_fails_or_is_not_there_is_a_reason_not_an_exception(self):
        rv, gw = self.reviewer(RuntimeError('no vision-capable model route'))
        out = rv.review(SHOTS)
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertIn('no vision-capable', out['reason'])
        self.assertEqual(len(gw.calls), 1)                                              # no retry loop of its own
        self.assertEqual(R.PlaytestReviewer(FakeModel(), today=date(2026, 12, 21)).review({})['status'], 'NOT_RUN')

    def test_the_prompt_and_the_answer_stay_in_the_evidence_shortened_and_without_secrets(self):
        secret = 'AIza' + 'A' * 35
        answer = dict(GOOD, findings=[dict(GOOD['findings'][0], problem=('the key ' + secret + ' ') + 'x' * 5000)])
        rv = R.PlaytestReviewer(FakeModel(answer), request_text='make a fighting game ' + secret, today=date(2026, 12, 21), journal=FakeJournal(), build_id='bld_t')
        out = rv.review(SHOTS)
        text = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(secret, text)
        self.assertLessEqual(len(out['answers'][0]), R.EVIDENCE_CHARS + 60)
        self.assertLessEqual(len(out['prompt']['user']), R.EVIDENCE_CHARS + 60)
        self.assertEqual(len(out['prompt']['sha256']), 16)

    def test_what_the_model_says_is_never_a_failure_of_the_probe(self):
        src = open(R.__file__, encoding='utf-8').read()
        self.assertNotIn('autonomous_core', src)           # it does not even import the type of a failure
        self.assertNotIn('findings.append', src)


class TheDurableCap(unittest.TestCase):
    """The owner's 0.30 USD is the cap of a BUILD. A build can run again after a crash, and the running total in memory starts from 0 then: the cap is held by the
    durable journal, one row per call written BEFORE the call (the way site_art holds the cost of its pictures)."""

    def fresh(self, journal, *answers, build='bld_t'):
        """A new reviewer on the same journal: a worker that came back after a crash (its memory is empty)."""
        gw = FakeModel(*answers)
        return R.PlaytestReviewer(gw, request_text='x', today=date(2026, 12, 21), journal=journal, build_id=build), gw

    def test_the_row_of_a_call_is_written_before_the_call(self):
        journal, seen = FakeJournal(), []
        rv, gw = self.fresh(journal, GOOD)
        original = gw.complete_json
        gw.complete_json = lambda **kw: (seen.append(sorted(journal.rows)), original(**kw))[1]
        self.assertEqual(rv.review(SHOTS)['status'], 'REVIEWED')
        self.assertEqual(seen, [['bld_t:playtest-review:1']])

    def test_a_crash_between_the_call_and_its_result_leaves_the_row_and_it_counts_as_paid(self):
        journal = FakeJournal()
        rv, gw = self.fresh(journal, SystemExit('the worker was killed'))
        with self.assertRaises(SystemExit):
            rv.review(SHOTS)
        self.assertEqual(sorted(journal.rows), ['bld_t:playtest-review:1'])

    def test_three_attempts_and_repair_rounds_after_crashes_never_pass_the_cap(self):
        journal, calls = FakeJournal(), 0
        for attempt in range(10):                                                    # ten workers, each of them dies in its first call or reviews a round and dies
            rv, gw = self.fresh(journal, *([SystemExit('killed')] if attempt % 2 else [GOOD, GOOD]))
            try:
                for _ in range(3):                                                    # three repair rounds of that attempt
                    rv.review(SHOTS)
            except SystemExit:
                pass
            calls += len(gw.calls)
        self.assertEqual(calls, R.MAX_SLOTS)
        self.assertLessEqual(R.MAX_SLOTS * R.CALL_ESTIMATE_USD, R.REVIEW_CAP_USD)
        self.assertEqual(len(journal.rows), R.MAX_SLOTS)
        last, gw = self.fresh(journal, GOOD)
        out = last.review(SHOTS)
        self.assertEqual((out['status'], gw.calls), ('STOPPED', []))
        self.assertIn('durable record', out['reason'])

    def test_no_journal_a_journal_that_does_not_survive_or_one_that_fails_means_no_call(self):
        from omni_prod.providers.image_provider import MemorySubmissionJournal
        for journal in (None, MemorySubmissionJournal(), FakeJournal(fail=RuntimeError('the database is down'))):
            rv, gw = self.fresh(journal, GOOD)
            out = rv.review(SHOTS)
            self.assertEqual((out['status'], gw.calls), ('STOPPED', []), journal)
        rv, gw = self.fresh(FakeJournal(), GOOD, build='')
        self.assertEqual((rv.review(SHOTS)['status'], gw.calls), ('STOPPED', []))              # no build id: no key, no call

    def test_the_slots_are_the_builds_not_the_whole_workers(self):
        journal = FakeJournal()
        for build in ('bld_a', 'bld_b'):
            rv, gw = self.fresh(journal, GOOD, build=build)
            self.assertEqual(rv.review(SHOTS)['status'], 'REVIEWED')
        self.assertEqual(sorted(journal.rows), ['bld_a:playtest-review:1', 'bld_b:playtest-review:1'])

    def test_the_default_journal_is_the_workers_pool_and_none_without_one(self):
        self.assertIsNone(B._review_journal())                                       # this process has no pool: no call is possible
        app = SimpleNamespace(_v28_pool=object())
        with fake_modules({'omni_prod.investor_app': app}):
            self.assertTrue(B._review_journal().durable)


class TheMoneyOnTheRealGateway(unittest.TestCase):
    """The review of #900 (2026-12-22): the real RoutedModelGateway and the real OpenAICompatibleGateway with ONLY the wire doubled. A slot is ONE request of at most
    MAX_TOKENS, whatever the answer is (fine, not JSON, cut every time, a timeout, a 503), and the attempt ledger of a build never passes the owner's 0.30 USD, at the
    prices of 2026 and at the doubled prices of 2027-01-01, over seven reviews of one build."""
    USAGE = {'prompt_tokens': 10_500, 'completion_tokens': R.MAX_TOKENS}

    class Wire:
        def __init__(self, mode):
            self.mode, self.bodies = mode, []

        def urlopen(self, req, timeout=None):
            import io
            import urllib.error
            body = json.loads(req.data.decode())
            self.bodies.append(body)
            if self.mode == 'timeout':
                raise TimeoutError('the read timed out')
            if self.mode in ('503', '429'):
                raise urllib.error.HTTPError(req.full_url, int(self.mode), 'unavailable', {}, io.BytesIO(b'{"error": "busy"}'))
            text, finish = {'fine': (json.dumps(GOOD), 'stop'), 'not_json': ('I can see a game with a green floor.', 'stop'), 'cut': ('{"findings": [{"kind": "cut_o', 'length')}[self.mode]
            class _Resp(io.BytesIO):
                headers = {}

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return _Resp(json.dumps({'id': f'r{len(self.bodies)}', 'model': 'gemini-3.8-flash', 'choices': [{'message': {'content': text}, 'finish_reason': finish}],
                                     'usage': TheMoneyOnTheRealGateway.USAGE}).encode())

    def run_build(self, mode, prices, build='bld_money', reviews=7, journal=None, budget=Decimal('50')):
        from omni_prod.attempt_ledger import TaskTaggedGateway
        from omni_prod.model_gateway import OpenAICompatibleGateway
        cat = json.dumps([dict(name='gemini-3-8-flash', provider='x', base_url='https://x.example/v1', model='gemini-3.8-flash', api_key_env='KEY', quality=85,
                               input_per_million=prices[0], output_per_million=prices[1])])
        wire = self.Wire(mode)
        gw = RoutedModelGateway(ranked=parse_model_catalog(cat, {'KEY': 'k'}), routing_policy=RoutingPolicy(minimum_quality=0),
                                policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=budget, max_external_calls_per_build=500),
                                gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=wire.urlopen), sleep=lambda s: None)
        journal = journal if journal is not None else FakeJournal()
        rv = R.PlaytestReviewer(TaskTaggedGateway(gw, 'game_playtest'), request_text='a fighting game', today=date(2026, 12, 21), journal=journal, build_id=build)
        out = [rv.review(SHOTS) for _ in range(reviews)]
        total = sum((r.metered_cost_usd if r.metered_cost_usd is not None else r.authorized_cost_usd) for r in gw.recorder.records)
        return wire, gw, out, total, journal, rv

    def test_one_request_a_slot_at_most_max_tokens_and_the_ledger_never_passes_the_cap_in_every_mode_at_both_prices(self):
        for mode in ('fine', 'not_json', 'cut', 'timeout', '503'):
            for prices in (('0.75', '3.75'), ('1.5', '7.5')):                       # 2026, and the announced doubling of 2027-01-01
                with self.subTest(mode=mode, prices=prices):
                    wire, gw, out, total, journal, rv = self.run_build(mode, prices)
                    self.assertTrue(all(b['max_tokens'] == 1500 for b in wire.bodies), [b['max_tokens'] for b in wire.bodies])        # the literal: the owner's cap does not follow a constant
                    self.assertEqual(len(wire.bodies), len(journal.rows), 'one request for each slot taken: no continuation, no repeat, no second route')
                    self.assertLessEqual(len(wire.bodies), R.MAX_SLOTS)
                    self.assertTrue(all(c['basis'].startswith('ledger') for o in out for c in o.get('calls', [])), 'every call is priced from the attempt ledger by its call id')
                    self.assertLessEqual(total, R.REVIEW_CAP_USD, f'the ledger holds {total} USD')
                    self.assertLessEqual(rv.spent, R.REVIEW_CAP_USD)
                    self.assertGreaterEqual(rv.spent, total - Decimal('0.0001'), 'the evidence never says less than the ledger holds')

    def test_a_build_that_keeps_asking_is_stopped_by_its_slots_and_the_ledger_still_holds_the_cap(self):
        for mode in ('fine', 'cut', 'timeout'):
            with self.subTest(mode=mode):
                wire, gw, out, total, journal, rv = self.run_build(mode, ('1.5', '7.5'), reviews=30)
                self.assertEqual(len(wire.bodies), R.MAX_SLOTS)
                self.assertEqual(out[-1]['status'], 'STOPPED')
                self.assertLessEqual(total, R.REVIEW_CAP_USD, f'the ledger holds {total} USD')

    def test_the_task_is_a_stage_of_the_plan_and_the_constants_are_the_owners(self):
        from omni_prod.agent_os.recorder import MODEL_TASK_STAGE
        self.assertEqual(MODEL_TASK_STAGE['game_playtest'], 'unit_tests')        # N3 and F4: a plan-governed build does not call this spend a violation, and no QA-review task is opened that nobody closes
        self.assertEqual((R.MAX_TOKENS, R.REVIEW_CAP_USD, R.MAX_CALLS, R.REQUEST_SECONDS), (1500, Decimal('0.30'), 2, 60))
        self.assertIn('game_playtest', task_policy.SINGLE_REQUEST_TASKS)

    def test_the_review_opens_no_plan_task_nobody_closes(self):
        """F4 of the review of #900: 'review' opened a QA-review task in the journal that a free game never closes (it read FAILED). The picture review runs inside the
        verification run, so its stage is the one that is RUNNING then: on_model opens nothing for it."""
        from omni_prod.agent_os.recorder import PlanBoundRecorder
        rec = PlanBoundRecorder.__new__(PlanBoundRecorder)
        rec.enforce = False
        opened = []
        rec._open = lambda stage: opened.append(stage)
        rec._close = lambda *a, **k: opened.append(('close', a))
        rec.on_model('game_playtest')
        self.assertEqual(opened, [])
        rec.on_model('review')
        self.assertEqual(opened, ['review'])                   # the QA review keeps opening its own task

    def test_a_refused_model_budget_is_a_review_that_did_not_run_not_a_failed_game(self):
        """F1 of the review of #900: ModelPolicyViolation is in control_exceptions(), so the refusal of the build's own model budget went up and the build FAILED
        (model_budget_exhausted) with the review on and passed with it off. The review is information only: NOT_RUN with the reason, no request sent."""
        from omni_prod.model_policy import ModelPolicyViolation
        wire, gw, out, total, journal, rv = self.run_build('fine', ('1.5', '7.5'), reviews=2, budget=Decimal('0.000001'))
        self.assertEqual([o['status'] for o in out], ['NOT_RUN', 'NOT_RUN'])
        self.assertEqual(len(wire.bodies), 0)
        self.assertTrue(all('ModelPolicyViolation' in o['reason'] or 'budget' in o['reason'].lower() for o in out), [o['reason'] for o in out])
        stage = TheWiring().stage_with(True, FakeModel(GOOD))
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}), \
                mock.patch.object(R.PlaytestReviewer, 'review', side_effect=ModelPolicyViolation('model_budget_exhausted')):
            report = stage._report(TheWiring().result())
        self.assertEqual(report.passed, True, 'a refused model budget of the review does not fail a game that passed')
        self.assertEqual(stage.last_probe['measures']['playtest']['review']['status'], 'NOT_RUN')

    def test_one_429_of_the_review_does_not_close_the_model_for_every_build(self):
        """F2 of the review of #900: with retries 0 the route was recorded RATE_LIMITED at once (`retry == retries`) and the flash was closed for 15 minutes for every build
        of every customer. Not for this task; every other task keeps main's behaviour (AnotherTaskIsUntouchedByTheSingleRequestRule)."""
        wire, gw, out, total, journal, rv = self.run_build('429', ('1.5', '7.5'), reviews=3)
        self.assertEqual(len(wire.bodies), 3, 'each review sent its own one request: the first 429 did not close the route')
        self.assertEqual(gw.health.state('gemini-3-8-flash').state, 'UNKNOWN')
        self.assertEqual([o['status'] for o in out], ['NOT_RUN'] * 3)

    def test_the_picture_tokens_are_the_gateways_own_bound(self):
        """F3: the estimate counts a picture at the number the gateway's authorization uses (routed_gateway.py: 3000 a picture)."""
        self.assertEqual(R.PICTURE_TOKENS, 3000)
        self.assertEqual(R.MAX_SLOTS, int(R.REVIEW_CAP_USD // R.CALL_ESTIMATE_USD))

    def test_a_cut_answer_is_not_run_and_its_slot_is_counted_and_a_non_json_answer_is_not_corrected(self):
        wire, gw, out, total, journal, rv = self.run_build('cut', ('0.75', '3.75'), reviews=1)
        self.assertEqual((out[0]['status'], len(wire.bodies)), ('NOT_RUN', 1))
        self.assertEqual(len(journal.rows), 1)
        wire, gw, out, total, journal, rv = self.run_build('not_json', ('0.75', '3.75'), reviews=1)
        self.assertEqual((out[0]['status'], len(wire.bodies)), ('NOT_RUN', 1), 'no correction for an answer that is not JSON')

    def test_the_worst_case_of_a_call_is_the_2027_price_at_the_ceiling_of_every_input_and_the_slots_follow(self):
        from omni_prod.intelligence.prices import price_at
        row = price_at('gemini-3.8-flash', date(2027, 1, 1))
        tokens_in = len(R.SYSTEM) + R.USER_CHARS + 3 * R.PICTURE_TOKENS
        exact = (Decimal(tokens_in) * row.input_per_million + Decimal(R.MAX_TOKENS) * row.output_per_million) / Decimal(1_000_000)
        self.assertGreaterEqual(R.CALL_ESTIMATE_USD, exact)
        self.assertLess(R.CALL_ESTIMATE_USD - exact, Decimal('0.001'))
        self.assertEqual(R.MAX_SLOTS, int(R.REVIEW_CAP_USD // R.CALL_ESTIMATE_USD))
        self.assertLessEqual(R.MAX_SLOTS * R.CALL_ESTIMATE_USD, R.REVIEW_CAP_USD)
        self.assertGreater(R.CALL_ESTIMATE_USD, R.worst_call_usd(date(2026, 12, 21)), 'the 2027 price is the higher one')

    def test_the_customer_request_is_cut_and_redacted_before_it_is_sent(self):
        secret = 'sk-' + 'a' * 40
        wire, gw, out, total, journal, rv = self.run_build('fine', ('0.75', '3.75'), reviews=0)
        gw2 = FakeModel(GOOD)
        big = R.PlaytestReviewer(gw2, request_text=('x' * 70_000) + ' ' + secret, today=date(2026, 12, 21), journal=FakeJournal(), build_id='b')
        big.review(SHOTS)
        sent = gw2.calls[0]['user']
        self.assertLessEqual(len(sent), R.USER_CHARS)
        self.assertNotIn(secret, sent)
        small = R.PlaytestReviewer(FakeModel(GOOD), request_text='hello ' + secret, today=date(2026, 12, 21), journal=FakeJournal(), build_id='b2')
        self.assertNotIn(secret, small.request_text)
        self.assertTrue(big.request_text_cut)

    def test_a_failed_call_is_counted_and_the_reason_is_cut_and_redacted(self):
        secret = 'sk-' + 'b' * 40
        rv, gw = self.helper_reviewer(RuntimeError(secret + ' ' + 'z' * 900))
        out = rv.review(SHOTS)
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertLessEqual(len(out['reason']), 300)
        self.assertNotIn(secret, out['reason'])
        self.assertEqual(len(out['calls']), 1)
        self.assertGreater(rv.spent, 0, 'a call that failed is a paid call until the ledger says otherwise')

    def helper_reviewer(self, *answers):
        gw = FakeModel(*answers)
        return R.PlaytestReviewer(gw, request_text='x', today=date(2026, 12, 21), journal=FakeJournal(), build_id='b'), gw

    def test_no_more_than_six_findings_are_kept(self):
        row = {'kind': 'cut_off_character', 'picture': 'open', 'problem': 'p', 'certainty': 'sure'}
        rv, gw = self.helper_reviewer({'findings': [dict(row) for _ in range(9)], 'not_sure': []})
        self.assertEqual(len(rv.review(SHOTS)['findings']), R.MAX_FINDINGS)

    def test_a_request_that_is_not_answered_in_time_is_given_up_and_counted(self):
        import threading
        release = threading.Event()

        class Slow(FakeModel):
            def complete_json(self, **kw):
                self.calls.append(kw)
                release.wait(5)
                return GOOD
        gw = Slow()
        rv = R.PlaytestReviewer(gw, request_text='x', today=date(2026, 12, 21), journal=FakeJournal(), build_id='b')
        with mock.patch.object(R, 'REQUEST_SECONDS', 0.05):
            out = rv.review(SHOTS)
        release.set()
        self.assertEqual(out['status'], 'NOT_RUN')
        self.assertIn('no answer within', out['reason'])
        self.assertEqual(len(rv.journal.rows), 1)

    def test_a_build_with_little_time_left_makes_no_call(self):
        gw = FakeModel(GOOD)
        rv = R.PlaytestReviewer(gw, request_text='x', today=date(2026, 12, 21), journal=FakeJournal(), build_id='b', time_left=lambda: R.MIN_BUILD_SECONDS_LEFT - 1)
        out = rv.review(SHOTS)
        self.assertEqual((out['status'], gw.calls, rv.journal.rows), ('STOPPED', [], {}))
        rv = R.PlaytestReviewer(FakeModel(GOOD), request_text='x', today=date(2026, 12, 21), journal=FakeJournal(), build_id='b', time_left=lambda: R.MIN_BUILD_SECONDS_LEFT + 1)
        self.assertEqual(rv.review(SHOTS)['status'], 'REVIEWED')

    def test_the_owners_stop_and_the_builds_time_limit_are_not_swallowed(self):
        from omni_prod.verification_verdict import control_exceptions
        control = control_exceptions()[0]
        rv, gw = self.helper_reviewer(control('stop'))
        with self.assertRaises(control):
            rv.review(SHOTS)
        stage = TheWiring().stage_with(True, FakeModel(GOOD))
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}), mock.patch.object(R.PlaytestReviewer, 'review', side_effect=control('stop')):
            with self.assertRaises(control):
                stage._report(TheWiring().result())
        broken = TheWiring().result()
        with mock.patch.object(B.FreeProbeExecutor, '_keep_shots_unsafe', side_effect=control('stop')), self.assertRaises(control):
            stage._keep_shots(broken)


class TheRouting(unittest.TestCase):
    """The REAL routed gateway, with doubles only at the provider: the task goes to Google's flash and to nothing else."""

    def gateway(self, calls):
        cat = json.dumps([dict(name=n, provider='x', base_url='https://x.example/v1', model=m, api_key_env='KEY', quality=q, input_per_million=i, output_per_million=o)
                          for n, m, q, i, o in (('openai-gpt-6-1-sol', 'gpt-6.1-sol', 90, '2.00', '8.00'), ('gemini-3-8-flash', 'gemini-3.8-flash', 85, '0.75', '3.75'),
                                                ('anthropic-claude-sonnet-5-5', 'claude-sonnet-5-5', 95, '2.00', '10.00'))])

        def factory(endpoint):
            class G:
                last_usage = None

                def complete_json(self, **kw):
                    calls.append(endpoint.model)
                    return dict(GOOD)
            return G()
        return RoutedModelGateway(ranked=parse_model_catalog(cat, {'KEY': 'k'}), routing_policy=RoutingPolicy(minimum_quality=0),
                                  policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('0.50'), max_external_calls_per_build=40),
                                  gateway_factory=factory, transient_retries=0, sleep=lambda s: None)

    def test_the_picture_task_goes_to_flash_and_the_ordinary_review_does_not(self):
        calls = []
        gw = self.gateway(calls)
        gw.complete_json(system='s', user='u', task='game_playtest', images=(JPEG,))
        self.assertEqual(calls, ['gemini-3.8-flash'])
        calls.clear()
        gw.complete_json(system='s', user='u', task='review', images=(JPEG,))
        self.assertEqual(calls, ['gpt-6.1-sol'], 'the ordinary review keeps its own station: this change does not move it')

    def test_no_other_model_is_eligible_for_the_picture_task(self):
        for model in ('gpt-6.1-sol', 'openai-gpt-6-1-sol', 'claude-sonnet-5-5', 'anthropic-claude-sonnet-5-5', 'gemini-3.1-flash-lite', 'gpt-6-luna'):
            self.assertFalse(task_policy.eligible('game_playtest', model_id=model, quality=100), model)
        for model in ('gemini-3.8-flash', 'gemini-3-8-flash'):
            self.assertTrue(task_policy.eligible('game_playtest', model_id=model, quality=85), model)
        self.assertEqual(task_policy.task_class('game_playtest').allow_models, task_policy.GAME_PLAYTEST_MODELS)

    def test_the_model_the_owner_approved_is_one_the_gateway_may_send_pictures_to_and_has_a_price(self):
        from omni_prod.intelligence.prices import price_at
        from omni_prod.vision_models import accepts_images
        self.assertTrue(accepts_images('gemini-3.8-flash'))
        self.assertEqual(price_at('gemini-3.8-flash', date(2026, 12, 21)).input_per_million, Decimal('0.75'))


class AnotherTaskIsUntouchedByTheSingleRequestRule(unittest.TestCase):
    """routed_gateway.py is shared code. A task that is not in SINGLE_REQUEST_TASKS (here `review`) sends exactly the requests main sends: 1 for a good answer,
    18 for an answer cut every time (continuations, 9 on the first route and 3 on the second) and 6 for a 503 (3 tries on each of 2 routes). The three numbers
    were measured on origin/main adbd7fad with the same two-route catalog and the same wire, and are the same on this branch."""

    def run_task(self, mode, task):
        import io
        import urllib.error
        from omni_prod.model_gateway import OpenAICompatibleGateway
        bodies = []

        def urlopen(req, timeout=None):
            bodies.append(json.loads(req.data.decode()))
            if mode in ('503', '429'):
                raise urllib.error.HTTPError(req.full_url, int(mode), 'u', {}, io.BytesIO(b'{}'))
            text, fin = ('{"a": "cut', 'length') if mode == 'cut' else ('{"ok": true}', 'stop')

            class _Resp(io.BytesIO):
                headers = {}

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return _Resp(json.dumps({'id': 'r', 'model': 'm1', 'choices': [{'message': {'content': text}, 'finish_reason': fin}],
                                     'usage': {'prompt_tokens': 100, 'completion_tokens': 50}}).encode())
        rows = [dict(name=n, provider=n, base_url=f'https://{n}.example/v1', model=n, api_key_env='KEY', quality=q, input_per_million='0.75', output_per_million='3.75')
                for n, q in (('m1', 85), ('m2', 80))]
        gw = RoutedModelGateway(ranked=parse_model_catalog(json.dumps(rows), {'KEY': 'k'}), routing_policy=RoutingPolicy(minimum_quality=0),
                                policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('50'), max_external_calls_per_build=500),
                                gateway_factory=lambda ep: OpenAICompatibleGateway(ep, urlopen=urlopen), sleep=lambda s: None)
        try:
            gw.complete_json(system='sys', user='user', max_tokens=500, task=task)
        except Exception:
            pass
        return len(bodies), [gw.health.state(n).state for n in ('m1', 'm2')]

    def test_review_sends_the_requests_main_sends(self):
        self.assertEqual([self.run_task(m, 'review') for m in ('fine', 'cut', '503', '429')],
                         [(1, ['HEALTHY', 'UNKNOWN']), (18, ['UNKNOWN'] * 2), (6, ['UNKNOWN'] * 2), (6, ['RATE_LIMITED'] * 2)])    # measured on origin/main fa1f0932 (the same on adbd7fad), requests and the health of the two routes


class TheWorkerPassesTheNightlyMarker(unittest.TestCase):
    """The real worker_tasks.game_engine_for and the real free_game_engine (only the sandbox, the rollout and the journal are doubled): the picture
    reviewer is wired for the owner's ordinary build, and for no other build (the review of #900: without this wiring it never ran)."""

    def reviewer_gateway(self, quote, user_id=None, owner_flag='owner'):
        from omni_prod import worker_tasks as W
        from omni_prod.pricing import OWNER_ACCOUNT_ID
        request = {'user_id': user_id or OWNER_ACCOUNT_ID, 'prompt': 'a football game', 'public_project_id': 'p1', 'output_kind': 'game'}
        if quote is not None:
            request['economics_quote'] = quote
        jobs = SimpleNamespace(get_request=lambda build_id: request)
        env = {'OMNI_GAME_FREE': owner_flag, 'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner', 'OMNI_GAME_FREE_ART': 'off'}
        with mock.patch.dict(os.environ, env), mock.patch('omni_prod.game_kit.builder.is_game_build', return_value=True), \
                mock.patch('omni_prod.feature_flags.output_rollout', return_value=True), \
                mock.patch('omni_prod.remote_sandbox.remote_executor_from_env', return_value=object()):
            engine = W.game_engine_for(jobs, 'bld_w', object(), object())
        return engine.executor.review_gateway

    def test_an_ordinary_owner_build_gets_the_reviewer(self):
        self.assertIsNotNone(self.reviewer_gateway({'components': {'llm_maximum_usd': '1.0', 'nightly_selftest': False}}))
        self.assertIsNotNone(self.reviewer_gateway({'components': {'llm_maximum_usd': '1.0'}}))        # no marker: not the nightly self-test

    def test_the_nightly_self_test_gets_none(self):
        self.assertIsNone(self.reviewer_gateway({'components': {'llm_maximum_usd': '1.0', 'nightly_selftest': True}}))

    def test_a_missing_or_unreadable_quote_gets_none(self):
        for quote in (None, {}, {'components': None}, {'components': {}}, {'components': 'x'}, {'components': {'nightly_selftest': 'no'}},
                      {'components': {'llm_maximum_usd': '1.0', 'nightly_selftest': 1}}):
            self.assertIsNone(self.reviewer_gateway(quote), quote)

    def test_the_helper_is_one_decision(self):
        from omni_prod.worker_tasks import _review_is_nightly
        self.assertFalse(_review_is_nightly({'economics_quote': {'components': {'a': 1}}}))
        self.assertTrue(_review_is_nightly({'economics_quote': {'components': {'a': 1, 'nightly_selftest': True}}}))
        self.assertTrue(_review_is_nightly(None))


class TheWiring(unittest.TestCase):
    """Who gets a reviewer: the owner's build, with the flag on. Nobody else, and nothing changes with the flag off."""

    def engine(self, owner, gateway=None):
        return B.free_game_engine(gateway if gateway is not None else FakeModel(GOOD), build_id='bld_t', owner=owner, nightly=False)

    def test_only_the_owners_build_gets_the_gateway(self):
        self.assertIsNone(self.engine(False).executor.review_gateway)
        self.assertIsNotNone(self.engine(True).executor.review_gateway)

    def test_a_nightly_self_test_build_and_a_caller_that_did_not_say_get_no_reviewer(self):
        """S4 of the review of #900: the nightly self-test runs on the owner's account. Not said (None) is not "not nightly": no reviewer."""
        for nightly in (True, None):
            ex = B.free_game_engine(FakeModel(GOOD), build_id='bld_t', owner=True, nightly=nightly).executor
            self.assertIsNone(ex.review_gateway, nightly)
        self.assertIsNotNone(B.free_game_engine(FakeModel(GOOD), build_id='bld_t', owner=True, nightly=False).executor.review_gateway)

    def test_a_build_without_a_gateway_has_none(self):
        ex = B.free_game_engine(None, build_id='bld_t', owner=True, nightly=False).executor
        self.assertIsNone(ex.review_gateway)

    def stage_with(self, owner, gateway, journal=None):
        from omni_prod.visual_qa import VisualQAExecutor
        engine = self.engine(owner, gateway)
        stage = engine.executor
        stage.review_journal = journal if journal is not None else FakeJournal()
        visual = VisualQAExecutor(stage)
        visual.screenshot_sink = lambda name, data: f'key/{name}'
        engine.executor = visual
        return stage

    def result(self):
        import base64
        shots = {n: base64.b64encode(d).decode() for n, d in SHOTS.items()}
        return {'ok': True, 'findings': [], 'measures': {'playtest': {'status': 'done', 'info': [], 'measures': {}, 'shots': shots}}}

    def test_the_wiring_hands_the_reviewer_the_builds_own_id_clock_and_request(self):
        """F5 of the review of #900: what builder._review_shots gives the reviewer. The build id keys the durable slots, the gateway's time_left is the build's clock, and
        the request goes through _req (the upload binding lines are a plain note) before it is sent."""
        flags = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}
        gw = FakeModel(GOOD)
        gw.time_left = lambda: 10                                    # under MIN_BUILD_SECONDS_LEFT
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_one', owner=True, request='RAW REQUEST', art_plan=object())
        with mock.patch.dict(os.environ, flags):
            stage._report(self.result())
        self.assertEqual(gw.calls, [], 'the build has 10 s left: the reviewer made no call')
        self.assertIn('left', stage.last_probe['measures']['playtest']['review']['reason'])
        gw2 = FakeModel(GOOD)
        gw2.time_left = lambda: 5000
        journal = FakeJournal()
        stage2 = self.stage_with(True, gw2, journal=journal)
        stage2.state = SimpleNamespace(build_id='bld_two', owner=True, request='RAW REQUEST', art_plan=object())
        with mock.patch.dict(os.environ, flags), mock.patch('omni_prod.game_free.builder._req', return_value='THE STRIPPED REQUEST'):
            stage2._report(self.result())
        self.assertEqual(len(gw2.calls), 1)
        self.assertIn('THE STRIPPED REQUEST', gw2.calls[0]['user'])
        self.assertNotIn('RAW REQUEST', gw2.calls[0]['user'])
        self.assertEqual(sorted(journal.rows), ['bld_two:playtest-review:1'], 'the slot is keyed by the build id of the build')

    def test_flag_off_no_call_and_no_review_in_the_evidence(self):
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'off'}):
            self.assertTrue(stage._report(self.result()).passed)
        self.assertEqual(gw.calls, [])
        self.assertNotIn('review', stage.last_probe['measures']['playtest'])

    def test_flag_owner_and_the_owners_build_one_call_and_the_result_is_information_only(self):
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='a fighting game')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}):
            report = stage._report(self.result())
        self.assertTrue(report.passed, 'a finding of the picture review never fails the game')
        self.assertEqual(len(gw.calls), 1)
        review = stage.last_probe['measures']['playtest']['review']
        self.assertEqual(review['status'], 'REVIEWED')
        self.assertEqual(stage.last_probe['findings'], [])
        self.assertEqual(report.failures, ())

    def test_the_review_flag_is_off_by_default_owner_is_the_only_other_value_and_an_unknown_one_raises(self):
        from omni_prod.game_free import flag as F
        self.assertEqual(F.playtest_review_mode({}), 'off')
        self.assertEqual(F.playtest_review_mode({'OMNI_GAME_PLAYTEST_REVIEW': ' Owner '}), 'owner')
        for bad in ('on', 'true', '1', 'all'):
            with self.assertRaises(ValueError, msg=bad):
                F.playtest_review_mode({'OMNI_GAME_PLAYTEST_REVIEW': bad})
        both = {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}
        self.assertTrue(F.playtest_review_enabled(True, both))
        self.assertFalse(F.playtest_review_enabled(False, both))
        self.assertFalse(F.playtest_review_enabled(True, {'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}))          # the pictures need the playtest
        self.assertFalse(F.playtest_review_enabled(True, {'OMNI_GAME_PLAYTEST': 'owner'}))

    def test_the_playtest_on_and_the_review_flag_off_makes_no_call_and_a_bad_value_is_not_run(self):
        """2026-12-22: the review has its own flag, off by default; OMNI_GAME_PLAYTEST=owner alone never sends a picture to a model."""
        for env in ({'OMNI_GAME_PLAYTEST': 'owner'}, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'off'}):
            gw = FakeModel(GOOD)
            stage = self.stage_with(True, gw)
            stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
            with mock.patch.dict(os.environ, env):
                self.assertTrue(stage._report(self.result()).passed)
            self.assertEqual(gw.calls, [], env)
            self.assertNotIn('review', stage.last_probe['measures']['playtest'])
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'on'}):
            self.assertTrue(stage._report(self.result()).passed)                    # the build goes on
        self.assertEqual(gw.calls, [])
        review = stage.last_probe['measures']['playtest']['review']
        self.assertEqual(review['status'], 'NOT_RUN')
        self.assertIn('OMNI_GAME_PLAYTEST_REVIEW', review['reason'])

    def test_the_review_flag_alone_without_the_playtest_makes_no_call(self):
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'off', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}):
            stage._report(self.result())
        self.assertEqual(gw.calls, [])

    def test_a_gateway_that_is_set_but_a_build_that_is_not_the_owners_makes_no_call(self):
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=False, request='x')            # the account is not the owner's: the flag alone is not enough
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}):
            stage._report(self.result())
        self.assertEqual(gw.calls, [])

    def test_the_running_total_is_the_builds_not_the_rounds(self):
        gw = FakeModel(*[GOOD] * 20, tokens=(1_000_000, 0))                 # 0.75 USD a call: over the cap after the first
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}):
            for _ in range(3):                                                # three repair rounds of one build
                stage._report(self.result())
        self.assertEqual(len(gw.calls), 1)
        self.assertEqual(stage.last_probe['measures']['playtest']['review']['status'], 'STOPPED')

    def test_a_review_that_raises_changes_no_verdict(self):
        gw = FakeModel(GOOD)
        stage = self.stage_with(True, gw)
        stage.state = SimpleNamespace(build_id='bld_t', owner=True, request='x')
        with mock.patch.dict(os.environ, {'OMNI_GAME_PLAYTEST': 'owner', 'OMNI_GAME_PLAYTEST_REVIEW': 'owner'}), mock.patch.object(R.PlaytestReviewer, 'review', side_effect=ValueError('boom')):
            self.assertTrue(stage._report(self.result()).passed)
        self.assertEqual(stage.last_probe['measures']['playtest']['review']['status'], 'NOT_RUN')

    def test_the_worker_still_builds_a_game_with_no_gateway_in_the_verification_chain(self):
        src = open(os.path.join(os.path.dirname(R.__file__), '..', 'worker_tasks.py'), encoding='utf-8').read()
        self.assertIn('return _verification_executor(None, game_stage=stage)', src)
        self.assertNotIn('game_playtest', src)                                # the worker is not touched by this change


if __name__ == '__main__':
    unittest.main()
