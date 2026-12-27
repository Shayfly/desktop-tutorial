"""E13 part 2: every build records its model time, attempts and cache reads, and the report turns exported builds into a
success rate and median, P95 and P99. The build here goes through the real worker function and the real router (only the
provider's answer is a double); the owner's query on a real database is in tests/test_owner_costs_pg.py."""
from __future__ import annotations

import json
import pathlib
import runpy
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import evidence_export, metrics, product_review, routed_gateway
from omni_prod.attempt_ledger import AttemptRecord, AttemptRecorder, TaskTaggedGateway
from omni_prod.build_cost_profile import CONTINUATION_MARK
from omni_prod.customer_views import strip_internal_economics
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.provider_usage import ProviderUsage
from tests.m5_worker_harness import ContractBuildHarness
from tests.test_owner_costs_pg import _catalog

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'build_timing_report.py'


class Provider:
    """The provider's answers in order: (seconds, cached tokens or None, error or None). Each prompt is 1000 tokens."""
    script: list = []
    clock = [0.0]

    def __init__(self, endpoint):
        self.endpoint, self.last_usage, self.last_response_model = endpoint, None, endpoint.model

    def complete_json(self, **kw):
        seconds, cached, error = Provider.script.pop(0)
        Provider.clock[0] += seconds
        if error:
            raise error
        self.last_usage = ProviderUsage(provider='labs', model=self.endpoint.model, external=True, request_id=None, request_id_source=None,
                                        response_id=None, input_tokens=1000, output_tokens=10, cached_tokens=cached,
                                        provider_reported_cost_usd=None, usage_reported=True)
        return {'ok': True}


def build(script, *, after=None, gateway=None):
    """One build through the real worker whose engine makes one model call per row of `script`. Returns the terminal write."""
    from decimal import Decimal
    Provider.script, Provider.clock = list(script), [0.0]
    gateway = gateway or routed_gateway.RoutedModelGateway(
        ranked=_catalog(), routing_policy=RoutingPolicy(minimum_quality=70),
        policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('5'), max_external_calls_per_build=50),
        gateway_factory=Provider, sleep=lambda s: None)
    gateway.bind_budget = lambda ceiling: {'effective_budget_usd': str(ceiling)}
    harness = ContractBuildHarness(gateway=gateway)

    def work(prompt):
        for _ in script:
            try:
                TaskTaggedGateway(gateway, 'codegen').complete_json(system='s', user='u', max_tokens=100)
            except Exception:
                pass                                  # the engine of a real build goes on to its next step
        if after:
            raise after
        return harness.result

    harness.engine.build = work
    clock = SimpleNamespace(monotonic=lambda: Provider.clock[0])
    with mock.patch.object(product_review, '_QUARANTINE_HISTORY', None), mock.patch.object(routed_gateway, 'time', clock):
        try:
            harness.run()
        except Exception as exc:
            if exc is not after:
                raise
    return harness.final


class WorkerRecordsModelCalls(unittest.TestCase):
    def test_a_build_records_its_model_time_attempts_and_cache(self):
        final = build([(2.5, 0, None), (4, 600, None), (1, None, None)])
        self.assertEqual(final['target'].value, 'ready')
        said = final['evidence_json']['model_calls']
        self.assertEqual((said['model_ms'], said['untimed'], said['attempts'], said['answered']), (7500, 0, 3, 3))
        self.assertEqual(said['cache'], {'reported': 2, 'hits': 1, 'input_tokens': 2000, 'read_tokens': 600})

    def test_a_failed_build_keeps_its_model_calls_and_the_failed_ones_are_counted(self):
        final = build([(3, 0, None), (2, None, ValueError('bad answer'))], after=RuntimeError('boom'))
        self.assertEqual(final['target'].value, 'failed')
        said = final['evidence_json']['model_calls']
        self.assertEqual((said['attempts'], said['answered'], said['answered'] + said['error'] + said['unknown']), (2, 1, 2))
        self.assertEqual(said['model_ms'], 5000)

    def test_a_measurement_that_breaks_does_not_fail_the_build(self):
        gateway = ContractBuildHarness().gateway
        gateway.recorder = SimpleNamespace(records=[AttemptRecord('verification', 0, 'verification', 'ok', latency_ms='x')])
        final = build([], gateway=gateway)
        self.assertEqual(final['target'].value, 'ready')
        self.assertEqual(final['evidence_json']['model_calls'], {'version': 1, 'not_measured': 'TypeError'})
        self.assertIn('stages', final['evidence_json']['stage_timing'])         # the other measurements are kept


class CustomerView(unittest.TestCase):
    def test_the_customer_never_receives_our_measurements(self):
        evidence = build([(1, 0, None)])['evidence_json']
        self.assertTrue({'model_calls', 'stage_timing'} <= set(evidence))
        seen = strip_internal_economics(evidence)
        self.assertEqual({'model_calls', 'stage_timing'} & set(seen), set())
        self.assertIn('gates', seen)                          # what the customer does see is kept


def record(**kw):
    return AttemptRecord(**{'task_type': 'codegen', 'attempt_seq': 0, 'kind': 'provider_call', 'outcome': 'ok', 'latency_ms': 100, **kw})


def evidence(*records):
    recorder = AttemptRecorder()
    for r in records:
        recorder.add(r)
    return metrics.model_call_evidence(SimpleNamespace(recorder=recorder))


class Evidence(unittest.TestCase):
    def test_the_time_of_a_continuation_is_not_added_twice(self):
        said = evidence(record(latency_ms=900), record(latency_ms=400, selection_reason=f'best; {CONTINUATION_MARK}1 of an answer'))
        self.assertEqual((said['model_ms'], said['attempts'], said['continuations']), (900, 2, 1))

    def test_a_call_still_open_is_untimed_and_not_zero(self):
        said = evidence(record(), record(outcome='unknown', latency_ms=None))
        self.assertEqual((said['model_ms'], said['untimed'], said['unknown']), (100, 1, 1))

    def test_fallbacks_and_checks_are_counted_apart(self):
        said = evidence(record(outcome='error'), record(fallback_rank=1),
                        record(kind='verification', task_type='verification', verification_class='PASS', latency_ms=30),
                        record(kind='verification', task_type='verification', verification_class='REPAIRABLE_FAIL', latency_ms=20))
        self.assertEqual((said['attempts'], said['fallbacks'], said['error'], said['model_ms']), (2, 1, 1, 200))
        self.assertEqual(said['checks'], {'runs': 2, 'passed': 1, 'ms': 50})

    def test_a_call_that_was_never_sent_is_not_an_attempt(self):
        said = evidence(record(), record(outcome='error', latency_ms=None))
        self.assertEqual((said['attempts'], said['error'], said['untimed'], said['not_sent']), (1, 0, 0, 1))

    def test_a_run_without_a_gateway_says_so(self):
        self.assertIn('not_measured', metrics.model_call_evidence(None))
        self.assertIn('not_measured', metrics.model_call_evidence(SimpleNamespace()))


def export(build_id, status='ready', *, partial=False, calls=None, **changed):
    said = {'version': 1, 'model_ms': 1000, 'untimed': 0, 'attempts': 4, 'continuations': 0, 'fallbacks': 0, 'answered': 3, 'error': 1, 'unknown': 0, 'not_sent': 0,
            'cache': {'reported': 4, 'hits': 1, 'input_tokens': 100, 'read_tokens': 25}, 'checks': {'runs': 2, 'passed': 1, 'ms': 5}, **changed}
    return {'build': {'id': build_id, 'status': status}, 'model_calls': said if calls is None else calls,
            'stage_timing': {'version': 1, 'partial': partial, 'queue_wait_ms': 1, 'run_ms': 5, 'stages': [{'stage': 'GENERATING', 'ms': 5}]}}


class Report(unittest.TestCase):
    def test_the_success_rate_counts_ready_and_failed_only(self):
        said = metrics.timing_report([export('a'), export('b'), export('c'), export('d', 'failed'), export('e', 'cancelled'), export('f', 'running')])
        self.assertEqual(said['success'], {'ready': 3, 'failed': 1, 'cancelled': 1, 'unfinished': 1, 'rate': 0.75})

    def test_no_finished_build_has_no_success_rate(self):
        self.assertIsNone(metrics.timing_report([export('a', 'cancelled')])['success']['rate'])

    def test_percentiles_are_over_builds_and_need_the_sample(self):
        said = metrics.timing_report([export(f'b{i}', model_ms=i) for i in range(1, 21)])['model']['ready']
        self.assertEqual(said['model_ms'], {'n': 20, 'median': 10.5, 'p95': 19, 'p99': None, 'left_out': 0})
        self.assertEqual(said['cache_share']['median'], 0.25)

    def test_what_is_left_out_is_counted_beside_each_figure(self):
        silent = {'reported': 0, 'hits': 0, 'input_tokens': 0, 'read_tokens': 0}
        said = metrics.timing_report([export('a'), export('again', partial=True), export('old', calls='NOT_RECORDED'),
                                      export('bad', model_ms=-1), export('open', untimed=1), export('silent', cache=silent)])['model']['ready']
        self.assertEqual({k: (said[k]['n'], said[k]['left_out']) for k in ('model_ms', 'attempts', 'cache_share')},
                         {'model_ms': (2, 4), 'attempts': (3, 3), 'cache_share': (2, 4)})
        self.assertEqual((said['totals']['builds'], said['totals']['left_out']), (3, 3))

    def test_the_totals_give_the_rates(self):
        said = metrics.timing_report([export('a', 'failed'), export('b', 'cancelled')])['model']['not_ready']['totals']
        self.assertEqual((said['attempts'], said['answered_rate']), (8, 0.75))
        self.assertEqual((said['cache']['hit_rate'], said['cache']['read_share'], said['checks']['pass_rate']), (0.25, 0.25, 0.5))

    def test_no_call_has_no_rate_instead_of_zero(self):
        said = metrics.timing_report([])['model']['ready']['totals']
        self.assertEqual((said['answered_rate'], said['cache']['hit_rate'], said['checks']['pass_rate']), (None, None, None))

    def test_the_workers_own_evidence_reaches_the_printed_report(self):
        """The whole way: the worker's evidence, the exporter, the script."""
        final = build([(2, 500, None), (4, 0, None)])
        row = ('bld_1', 'p', 'ready', 'READY', None, None, 0, None, 'c', 'f', 0, 0, json.dumps(final['evidence_json'], default=str), None)
        rows = iter([row])
        conn = SimpleNamespace(execute=lambda sql, params=None: SimpleNamespace(fetchone=lambda: next(rows, None), fetchall=lambda: []))
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, 'b.json').write_text(json.dumps(evidence_export.export(conn, 'bld_1', {})), encoding='utf-8')
            done = subprocess.run([sys.executable, str(SCRIPT), tmp], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Success rate: 100% (1 ready, 0 failed)', done.stdout)
        self.assertIn('MODEL TIME     median 6.0 s (n=1)', done.stdout)
        self.assertIn('CACHE SHARE    median 25% (n=1)', done.stdout)
        self.assertIn('image and video generation is not included', done.stdout)
        self.assertIn('2 attempts, 100% answered', done.stdout)
        self.assertIn('the gates that run after the sandbox are not in it', done.stdout)

    def test_one_failure_among_many_is_never_printed_as_100_percent(self):
        space = runpy.run_path(str(SCRIPT))
        self.assertEqual([space['percent'](v) for v in (None, 0, 0.25, 300 / 301, 9999 / 10000, 1)],
                         ['none', '0%', '25%', '99.7%', '99.9%', '100%'])


if __name__ == '__main__':
    unittest.main()
