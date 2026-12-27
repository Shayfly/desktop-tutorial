"""OMNI_BUSINESS_KIT and OMNI_TENANT_ISOLATION_CHECK = owner: on for the owner's account and for no other (E07).

Each place that reads one of the two flags is run with the owner's account, with another account and with none.
"""
from datetime import datetime, timezone
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod import behavior_acceptance as behavior
from omni_prod import business_kit as B
from omni_prod import codegen_tools, gate_replay, investor_app, worker_tasks
from omni_prod import web_saas_tenant_isolation as tenants
from omni_prod.behavior_acceptance import BehaviorAcceptanceExecutor
from omni_prod.feature_flags import owner_or_all
from omni_prod.pricing import OWNER_ACCOUNT_ID as OWNER
from omni_prod.product_architect import ProductArchitect
from tests import test_business_kit as kit_tests
from tests import test_m5_build_economics as economics
from tests.test_business_kit_files import TEXT
from tests import test_tenant_isolation_check as tenant_tests
from tests.m5_worker_harness import ContractBuildHarness

OTHERS = ('usr_other', OWNER + 'x', OWNER.lower(), '', None)


def flags(value):
    return mock.patch.dict(os.environ, {B.FLAG: value, tenants.TENANT_FLAG: value})


class WhoGetsIt(unittest.TestCase):
    def test_each_value_reaches_the_accounts_it_names(self):
        for value, owner, other in (('off', False, False), ('', False, False), ('owner', True, False), (' Owner ', True, False), ('on', True, True)):
            with flags(value):
                for read in (B.enabled, tenants.tenant_check_enabled):
                    self.assertIs(read(OWNER), owner, value)
                    self.assertEqual({read(a) for a in OTHERS}, {other}, value)
                self.assertIs(B.enabled(), other)

    def test_an_operator_list_does_not_widen_it_and_another_value_raises(self):
        with flags('owner'), mock.patch.dict(os.environ, OMNI_FOUNDER_ACCOUNT_IDS='usr_other'):
            self.assertFalse(B.enabled('usr_other'))
        for value in ('all', '1', 'true', 'owners'):
            for account in (OWNER, None):
                with flags(value), self.assertRaisesRegex(ValueError, "must be 'off', 'owner' or 'on'"):
                    owner_or_all(B.FLAG, account)


class TheContract(unittest.TestCase):
    def compiled(self, account):
        with flags('owner'):
            return ProductArchitect(account_id=account).compile(TEXT, project_id='p', contract_version=1)

    def storage(self, contract):
        return {r.kind: r.connection_mode for r in contract.infrastructure}['object_storage']

    def test_only_the_owners_contract_keeps_files_inside_the_product(self):
        self.assertEqual(self.storage(self.compiled(OWNER)), 'SELF_CONTAINED')
        self.assertEqual({self.storage(self.compiled(a)) for a in OTHERS}, {'PLATFORM_MANAGED'})

    def test_what_the_conversation_asks_of_a_contract_is_the_same_with_no_account(self):
        # The chat's gate and the plan's dismissal compile with no account and read only these.
        one, other = self.compiled(OWNER), self.compiled(None)
        self.assertEqual(one.unresolved_questions, other.unresolved_questions)
        self.assertEqual([r.key for r in one.capability_plan.requirements], [r.key for r in other.capability_plan.requirements])
        self.assertEqual([r.kind for r in one.infrastructure], [r.kind for r in other.infrastructure])

    def test_the_plan_and_the_build_compile_for_the_account_that_asks(self):
        seen, plans = [], mock.MagicMock()
        plans.subscriptions.plan_for.return_value = economics.PLAN_CATALOG[economics.PlanCode.BASIC]
        with mock.patch.object(investor_app, 'build_plan_preview', side_effect=lambda **k: seen.append(k['architect'].account_id) or {}), \
                mock.patch.object(investor_app, '_v28', plans), \
                mock.patch.object(investor_app, '_internal_qa_funding', return_value=(None, False)):
            investor_app._plan_admission('usr_plan', 'p', 'x', None, None, 'he')
        self.assertEqual(seen, ['usr_plan'])
        case = economics.DurableBuildRouteReservationTests('test_denied_total_reservation_enqueues_nothing')
        with mock.patch.object(investor_app, 'ProductArchitect', side_effect=lambda **k: seen.append(k.get('account_id'))):
            case._run()
        self.assertEqual(seen, ['usr_plan', 'usr_1'])


class TheBuild(unittest.TestCase):
    def test_only_the_owners_build_is_given_the_kit(self):
        with flags('owner'):
            self.assertEqual(B.install(kit_tests.engine()[0], contract=kit_tests.SCOPE, account_id=OWNER), 'on')
            for account in OTHERS:
                e, _ = kit_tests.engine()
                before = (e.architect, e.executor)
                self.assertEqual(B.install(e, contract=kit_tests.SCOPE, account_id=account), 'flag_off')
                self.assertEqual((e.architect, e.executor), before)

    def test_only_the_owners_product_is_attacked_by_a_second_organisation(self):
        files = tenant_tests.product()                         # without the kit: a product that holds it is checked for everyone
        for account, ran in ((OWNER, 'RUN'), ('usr_other', None), (None, None)):
            e, acceptance = kit_tests.engine()
            behavior.bind_account(e.executor, OWNER)
            behavior.bind_account(e.executor, account)         # nothing of the one before stays
            with flags('owner'):
                self.assertTrue(e.executor.execute(repository=files, spec=tenant_tests.SPEC).passed)
            self.assertEqual(acceptance.last_report.get('organisations'), ran, account)

    def test_the_worker_tells_whose_build_it_is(self):
        for account, kit in ((OWNER, 'separate organisations'), ('usr_other', None)):
            with flags('owner'):
                contract = ProductArchitect(account_id=account).compile(kit_tests.SCOPE['prompt'] + ' התחברות עם אימייל וסיסמה.', project_id='p', contract_version=1)
                h, seen = ContractBuildHarness(contract), []
                h.jobs.request['user_id'], h.workspace.history.return_value, h.engine.architect = account, [], kit_tests.Architect()

                def build(prompt):
                    acceptance = behavior.find_in_chain(h.engine.executor, BehaviorAcceptanceExecutor)
                    seen.append((acceptance.account_id, acceptance.scope is not None, (B.report(h.engine) or {}).get('why')))
                    return h.result
                h.engine.build = build
                h.run()
            self.assertEqual(seen, [(account, True, kit)])

    def test_a_change_is_judged_for_the_account_that_owns_the_product(self):
        acceptance, seen = BehaviorAcceptanceExecutor(None), []

        def stop(executor, repository, history=None):
            seen.append(executor.account_id)
            raise RuntimeError('far enough')
        jobs, workspace = mock.MagicMock(), mock.MagicMock(pool=None)
        jobs.get_request.return_value = {'project_id': 'p', 'source_version_id': 'v', 'user_id': 'usr_change', 'followup': 'x'}
        workspace.get.return_value.repository.return_value = {'index.html': '<h1>x</h1>'}      # a real version is a dict of files: the change's guards read it
        with mock.patch.object(B, 'guard_change', stop), self.assertRaisesRegex(RuntimeError, 'far enough'):
            worker_tasks._run_modification_job('m', jobs=jobs, workspace=workspace, spec_repo=mock.MagicMock(), subscriptions=mock.MagicMock(),
                                              components_factory=lambda: (None, None, None, acceptance, SimpleNamespace()),
                                              quality_fn=None, security_fn=None, rights_engine=None)
        self.assertEqual(seen, ['usr_change'])

    def test_the_writers_own_run_is_for_the_same_account(self):
        built, fresh = BehaviorAcceptanceExecutor(None), BehaviorAcceptanceExecutor(None)
        built.account_id = 'usr_writer'
        session = SimpleNamespace(chain_factory=lambda: fresh, core=SimpleNamespace(executor=built, _acceptance_scope=lambda: None))
        with mock.patch('omni_prod.visual_qa.VisualQAExecutor', BehaviorAcceptanceExecutor), \
                mock.patch.object(codegen_tools, '_on_top', return_value=(fresh, [], [])):
            codegen_tools.Session._chain(session)
        self.assertEqual(fresh.account_id, 'usr_writer')

    def test_a_replay_is_for_the_account_that_built_the_version(self):
        chains = []

        def chain(*_, **__):
            chains.append(BehaviorAcceptanceExecutor(None))
            chains[-1].execute = mock.MagicMock(side_effect=RuntimeError('far enough'))
            return chains[-1]
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        pool = mock.MagicMock()
        pool.connection.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = [
            ('v1', 'p', 'k', 'website', 'usr_first', None, now), ('v2', 'p', 'k', 'website', 'usr_second', None, now)]
        with mock.patch.object(investor_app, '_verification_executor', chain), mock.patch.object(investor_app, '_v28_pool', pool), \
                mock.patch.object(investor_app, '_v28', mock.MagicMock()), mock.patch.object(gate_replay, '_replay_screenshots'), \
                mock.patch.object(worker_tasks, 'contract_scope_for_version', return_value=None), \
                mock.patch('omni_prod.spec_repository.PostgresSpecRepository'):
            gate_replay.verify_versions(2)
        self.assertEqual([c.account_id for c in chains], ['usr_first', 'usr_second'])


if __name__ == '__main__':
    unittest.main()
