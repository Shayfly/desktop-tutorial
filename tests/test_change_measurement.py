"""The owner, 2026-11-29: "measure every change, so we know how to estimate the customer's cost in the future".

Root cause found before the fix (investigation of 2026-11-29): a change request (modification, free repair, screenshot fix) wrote
its provider cost in one place only, `resolve_modification_billing` -> `settle(actual_provider_cost_usd=spent)`, where `spent` is
the AUTHORIZED worst-case ledger (`RoutedModelGateway.state.external_spend_usd`), not a measurement; a free change (`release()`)
recorded no cost at all; and nothing named the action type. A new build is already measured at the source (cost_record).

What is proved here, on the real `_run_modification_job` (the collaborators are the fakes of tests/test_m4_worker.py; the
measurement code, the usage ledger and the metering are the real ones):
  * a change's evidence carries `measurement`: account, project, action type, the measured provider cost and its basis;
  * a provider-reported (or metered) cost is recorded as the measurement, non-zero;
  * a cost that was NOT measured is None with basis 'estimated', never 0, and the authorized worst case is only the estimate;
  * no external call is a measured zero; a free repair is measured too; the failure paths carry it;
  * the settlement itself is unchanged (payments are frozen by the owner);
  * the owner's usage summary adds measured costs only and counts the rest as unmeasured.

Run with: python3 -m unittest tests.test_change_measurement -v"""
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from omni_prod import worker_tasks
from omni_prod.owner_costs import _intake_action, summarize_usage
from omni_prod.product_spec import ProductSpec
from omni_prod.provider_usage import ProviderUsage, ProviderUsageLedger
from tests.test_m4_worker import EVOLVED_SPEC, ModHarness, RaisingRepairer


def _usage(request_id, cost):
    return ProviderUsage(provider='labs', model='writer-1', external=True, request_id=request_id, request_id_source='header',
                         response_id=request_id, input_tokens=1000, output_tokens=2000, cached_tokens=0,
                         provider_reported_cost_usd=cost, usage_reported=True)


def _record(metered, authorized='0.40', task='codegen'):
    return SimpleNamespace(kind='provider_call', metered_cost_usd=metered, authorized_cost_usd=Decimal(authorized),
                           provider_reported_cost_usd=None, input_tokens=1000, output_tokens=2000, model='writer-1',
                           provider='labs', task_type=task, selection_reason='ranked', price_catalog_version='cat-1')


def _harness(*, ledger=None, records=None, **kw):
    h = ModHarness(**kw)
    if ledger is not None:
        h.gateway.usage = ledger
    if records is not None:
        h.gateway.recorder = SimpleNamespace(records=records)
    return h


class ChangeMeasurementOnTheWorkerPath(unittest.TestCase):
    def measurement(self, h):
        return h.jobs.final['evidence_json']['measurement']

    def test_a_provider_reported_cost_is_recorded_non_zero_with_the_account_and_project(self):
        h = _harness(category='change_request', spend='0.50', calls=2,
                     ledger=ProviderUsageLedger([_usage('r1', Decimal('0.0123')), _usage('r2', Decimal('0.0200'))]))
        self.assertEqual(h.run(), 'READY_FOR_REVIEW')
        m = self.measurement(h)
        self.assertEqual(m['schema'], 'change-measurement/1')
        self.assertEqual((m['account_id'], m['project_id'], m['action_type']), ('u1', 'tenant_abc', 'modification'))
        self.assertEqual(Decimal(m['provider_cost_usd']), Decimal('0.0323'))
        self.assertEqual((m['cost_basis'], m['cost_basis_detail'], m['external_model_calls']), ('measured', 'PROVIDER_REPORTED', 2))
        self.assertEqual(m['authorized_usd'], '0.50')
        # the settlement is exactly what it was: the authorized spend, as before (payments are frozen)
        h.subs.settle.assert_called_once_with(build_id='mod_1', actual_provider_cost_usd=Decimal('0.50'))

    def test_metered_tokens_times_price_is_a_measurement_too(self):
        h = _harness(category='change_request', spend='0.80', calls=2,
                     records=[_record(Decimal('0.0100')), _record(Decimal('0.0250'))])
        h.run()
        m = self.measurement(h)
        self.assertEqual((Decimal(m['provider_cost_usd']), m['cost_basis']), (Decimal('0.0350'), 'measured'))

    def test_a_cost_that_was_not_measured_is_none_never_zero(self):
        # the gateway exposes no usage ledger: two calls were made, the cost is unknown; 0.50 is the authorized worst case
        h = _harness(category='change_request', spend='0.50', calls=2)
        h.run()
        m = self.measurement(h)
        self.assertIsNone(m['provider_cost_usd'])
        self.assertEqual(m['cost_basis'], 'estimated')
        self.assertEqual(m['authorized_usd'], '0.50')
        self.assertEqual(m['external_model_calls'], 2)

    def test_a_call_without_a_metered_cost_makes_the_whole_change_unmeasured(self):
        h = _harness(category='change_request', spend='0.80', calls=2,
                     records=[_record(Decimal('0.0100')), _record(None)])
        h.run()
        m = self.measurement(h)
        self.assertIsNone(m['provider_cost_usd'])
        self.assertEqual((m['cost_basis'], m['unmeasured_items']), ('estimated', 1))

    def test_no_external_call_is_a_measured_zero_and_a_free_repair_is_measured_as_a_repair(self):
        h = ModHarness(category='missing_requirement', acceptance_ids=('A1',))
        h.run()
        m = self.measurement(h)
        self.assertEqual((m['action_type'], m['provider_cost_usd'], m['cost_basis'], m['authorized_usd']),
                         ('repair', '0', 'measured', None))
        h.subs.release.assert_called_once_with(build_id='mod_1')

    def test_a_free_repair_that_spent_real_money_records_it_though_release_does_not(self):
        h = _harness(category='system_bug', acceptance_ids=('A1',), spend='0.30', calls=1,
                     ledger=ProviderUsageLedger([_usage('r1', Decimal('0.0071'))]))
        h.run()
        m = self.measurement(h)
        self.assertEqual((m['action_type'], Decimal(m['provider_cost_usd'])), ('repair', Decimal('0.0071')))
        h.subs.release.assert_called_once_with(build_id='mod_1')     # nothing is charged; the cost is on record

    def test_the_failure_path_carries_the_measurement_too(self):
        h = _harness(spend='0.10', calls=1, repairer=RaisingRepairer(),
                     ledger=ProviderUsageLedger([_usage('r1', Decimal('0.0040'))]))
        with self.assertRaises(RuntimeError):
            h.run()
        self.assertEqual(h.jobs.final['error_code'], 'worker_exception')
        m = self.measurement(h)
        self.assertEqual((Decimal(m['provider_cost_usd']), m['account_id'], m['project_id']),
                         (Decimal('0.0040'), 'u1', 'tenant_abc'))

    def test_a_screenshot_fix_whose_result_cannot_be_saved_still_carries_the_measurement(self):
        # K1 path (result_not_saved): the completion the database refused ends the row FAILED with the reservation released;
        # the cost the change really incurred stays on record, as on every other exit
        from unittest import mock
        from omni_prod import shot_fix as SF
        request = {'project_id': 'tenant_abc', 'user_id': 'u1', 'source_version_id': 'v10', 'target_markets': ('US',),
                   'rights_evidence': [], 'followup': f"{SF.REF_MARK}prj_1:{'a' * 64}\nthe button is cut off"}
        h = _harness(category='change_request', spend='0.20', calls=1, request=request,
                     ledger=ProviderUsageLedger([_usage('r1', Decimal('0.0090'))]))
        h.subs.reserved_credits.return_value = 0        # a screenshot fix the worker admitted with no credits (measure_only)
        outcome = SimpleNamespace(
            kind='shot_fix', status='ready_for_review', billable=True, repair_rounds=0, gates=None,
            assessment=SimpleNamespace(category='change_request', reason='screenshot fix'),
            candidate_repository={'app.py': 'WORKING'}, candidate_spec=ProductSpec.from_dict(EVOLVED_SPEC),
            to_evidence_dict=lambda: {'kind': 'shot_fix'})
        calls = []
        real_complete = h.jobs.complete

        def complete(modification_id, **kw):
            calls.append(kw)
            if len(calls) == 1:
                raise RuntimeError('the database refused the completion')
            return real_complete(modification_id, **kw)
        h.jobs.complete = complete
        with mock.patch.object(worker_tasks, 'CandidateModificationEngine',
                               lambda **kw: SimpleNamespace(propose=lambda **k: outcome)):
            with self.assertRaises(RuntimeError):
                h.run()
        final = h.jobs.final
        self.assertEqual(final['error_code'], 'result_not_saved')
        m = final['evidence_json']['measurement']
        self.assertEqual((m['action_type'], Decimal(m['provider_cost_usd']), m['account_id'], m['project_id']),
                         ('screenshot_fix', Decimal('0.0090'), 'u1', 'tenant_abc'))

    def test_a_screenshot_fix_is_its_own_action_type(self):
        outcome = SimpleNamespace(kind='shot_fix', assessment=SimpleNamespace(category='change_request'))
        self.assertEqual(worker_tasks._measurement_action(outcome), 'screenshot_fix')
        outcome = SimpleNamespace(kind='change', assessment=SimpleNamespace(category='change_request'))
        self.assertEqual(worker_tasks._measurement_action(outcome), 'modification')


class UsageSummary(unittest.TestCase):
    NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

    def act(self, account, action, cost, *, basis=None, estimate=None, credits=0, reservation=None, project='p1'):
        return {'id': 'x', 'account': account, 'project': project, 'action': action, 'status': 'READY', 'cost': cost,
                'basis': basis or ('measured' if cost is not None else 'unmeasured'), 'estimate': estimate,
                'credits': credits, 'reservation': reservation, 'at': self.NOW}

    def test_measured_costs_are_added_and_an_unmeasured_one_is_counted_not_added_as_zero(self):
        rows = summarize_usage([
            self.act('a1', 'modification', Decimal('0.0300'), credits=30, reservation='SETTLED'),
            self.act('a1', 'modification', Decimal('0.0100'), credits=30, reservation='RELEASED'),
            self.act('a1', 'modification', None, basis='estimated', estimate=Decimal('0.5'), credits=30, reservation='SETTLED'),
            self.act('a1', 'conversation_turn', Decimal('0.0004')),
            self.act('a2', 'new_build', Decimal('0.2500'), credits=500, reservation='SETTLED', project='p9'),
        ], days=30, now=self.NOW)['per_account_action']
        by = {(r['account_id'], r['action_type']): r for r in rows}
        mod = by[('a1', 'modification')]
        self.assertEqual((mod['actions'], mod['measured_actions'], mod['unmeasured_actions']), (3, 2, 1))
        self.assertEqual(Decimal(mod['measured_cost_usd']), Decimal('0.04'))
        self.assertEqual(Decimal(mod['estimated_cost_usd']), Decimal('0.5'))
        self.assertEqual(Decimal(mod['average_measured_cost_usd']), Decimal('0.02'))
        self.assertEqual((mod['credits_charged'], mod['credits_released']), (60, 30))
        self.assertIsNone(by[('a1', 'conversation_turn')]['estimated_cost_usd'])
        self.assertEqual(by[('a2', 'new_build')]['credits_charged'], 500)

    def test_an_account_with_only_unmeasured_actions_has_no_average_and_a_zero_is_not_invented(self):
        (row,) = summarize_usage([self.act('a1', 'screenshot_fix', None)], days=30, now=self.NOW)['per_account_action']
        self.assertEqual((row['measured_actions'], row['unmeasured_actions']), (0, 1))
        self.assertIsNone(row['average_measured_cost_usd'])

    def test_an_account_with_nothing_measured_has_no_measured_cost_not_a_zero(self):
        (row,) = summarize_usage([self.act('a1', 'screenshot_fix', None)], days=30, now=self.NOW)['per_account_action']
        self.assertIsNone(row['measured_cost_usd'])
        (row,) = summarize_usage([self.act('a1', 'repair', Decimal('0'))], days=30, now=self.NOW)['per_account_action']
        self.assertEqual(Decimal(row['measured_cost_usd']), 0)      # a measured true zero is still a number

    def test_an_intake_reservation_is_mapped_to_its_action_by_its_task(self):
        def row(task):
            return ('ir_1', 'a1', 'p1', 'SETTLED', 'CONFIRMED', Decimal('0.002'), task, self.NOW)
        self.assertEqual(_intake_action(row('screenshot_fix'))['action'], 'screenshot_fix')
        self.assertEqual(_intake_action(row('direction_sketch'))['action'], 'direction_sketch')
        self.assertEqual(_intake_action(row('conversation'))['action'], 'conversation_turn')
        self.assertEqual(_intake_action(row(''))['action'], 'conversation_turn')

    def test_a_measured_true_zero_stays_a_measured_action(self):
        (row,) = summarize_usage([self.act('a1', 'repair', Decimal('0'))], days=30, now=self.NOW)['per_account_action']
        self.assertEqual((row['measured_actions'], row['unmeasured_actions']), (1, 0))


if __name__ == '__main__':
    unittest.main()
