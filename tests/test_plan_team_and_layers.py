"""The team of a plan-driven build is chosen by the product, and independent checks of one layer of the plan run together
(planning/team.py, planning/parallel.py). No database, no provider: the model is a scripted one on loopback behind the real
gateway, the checks are stubs in the real VerificationGroup. The worker's own path is in tests/test_plan_drives_build_pg.py."""
import itertools
import os
import threading
import time
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from omni_prod.agent_os.recorder import PlanBoundRecorder
from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
from omni_prod.build_control import BuildCancelled
from omni_prod.intake import contract as C
from omni_prod.planning.architect import ChiefArchitect
from omni_prod.planning.contracts import plan_problems
from omni_prod.planning.graph import ExecutionGraph
from omni_prod.planning.parallel import PlanLayers, at_once
from omni_prod.planning.team import checked
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.verification_group import VerificationGroup
from tests.test_conversation_os import complete_brief
from tests.test_plan_driven_execution import plan_graph

HEBREW_TEAM_APP = 'מערכת פנימית לצוות שלי למעקב אחרי השאלת ציוד, בעברית, עם התחברות. בלי מידע אישי. תחליט אתה על השאר'


def contract(**change):
    c = C.build(complete_brief())
    for k, v in change.items():
        setattr(c, k, v)
    return c


def plan(c, flag='owner', account=OWNER_ACCOUNT_ID) -> dict:
    with mock.patch.dict(os.environ, {'OMNI_PLAN_DRIVEN': flag}):
        return ChiefArchitect().plan(c, account_id=account)


def stages(p) -> dict:
    return {t['stage']: t['responsible_agent'] for t in p['execution_graph']['tasks']}


CORE = {t['stage'] for t in plan_graph()['tasks']}


class TheTeam(unittest.TestCase):
    def added(self, c) -> dict:
        p = plan(c)
        self.assertEqual((p['graph_problems'], p['executable']), ([], True))
        self.assertEqual(plan_problems(ExecutionGraph.from_dict(p['execution_graph'])), [])
        self.assertEqual(ExecutionGraph.from_dict(p['execution_graph']).fingerprint(), p['graph_fingerprint'])
        team = stages(p)
        self.assertLessEqual(CORE, set(team))                       # nobody of the build itself is ever left out
        self.assertEqual({m['agent'] for m in p['team']['members']}, {a for s, a in team.items() if s not in CORE})
        return {s: a for s, a in team.items() if s not in CORE}

    def test_products_of_different_kinds_and_complexity_get_different_teams(self):
        states, data, rtl = {'app_states': 'ux_ui_design_agent'}, {'data': 'database_agent'}, {'rtl': 'localization_rtl_agent'}
        for change, expected in (
                ({'product_family': 'website', 'languages': ['en'], 'complexity': 'standard'}, {}),
                ({'product_family': 'website', 'languages': ['he'], 'complexity': 'complex'}, rtl),
                ({'product_family': 'web_app', 'languages': ['en'], 'complexity': 'simple'}, states),
                ({'product_family': 'web_app', 'languages': ['en'], 'complexity': 'standard'}, {**states, **data}),
                ({'product_family': 'web_app', 'languages': ['ar'], 'complexity': 'complex'}, {**states, **data, **rtl})):
            with self.subTest(change):
                self.assertEqual(self.added(contract(**change)), expected)

    def test_a_real_hebrew_request_gets_its_team(self):
        c = C.build(complete_brief(HEBREW_TEAM_APP))
        driven, main = plan(c), plan(c, 'off')
        self.assertEqual(stages(driven).keys() - CORE, {'rtl', 'app_states'})
        self.assertEqual((driven['executable'], driven['feasibility']), (main['executable'], main['feasibility']))

    def test_a_member_costs_nothing_and_nothing_waits_for_it(self):
        g = ExecutionGraph.from_dict(plan(contract(languages=['he'], complexity='complex'))['execution_graph'])
        for t in (t for t in g.tasks if t.stage not in CORE):
            with self.subTest(t.stage):
                self.assertEqual((t.maximum_authorized_cost_usd, t.model_task), (0, None))
                self.assertEqual((g.descendants(t.task_id), g.invalidated_by({t.task_id})), (set(), set()))

    def test_with_the_flag_off_or_for_another_account_the_plan_is_mains(self):
        c = contract(languages=['he'], complexity='complex')
        with mock.patch.dict(os.environ):
            os.environ.pop('OMNI_PLAN_DRIVEN', None)
            main = ChiefArchitect().plan(c)
        self.assertEqual(stages(main).keys(), CORE)
        self.assertNotIn('team', main)
        for flag, account in (('off', OWNER_ACCOUNT_ID), ('owner', 'usr_somebody_else'), ('owner', None)):
            with self.subTest((flag, account)):
                self.assertEqual(plan(c, flag, account), main)

    def test_a_bad_value_of_the_flag_does_not_break_the_conversation_and_is_said(self):
        with self.assertLogs('omni_prod.planning.architect', 'ERROR') as log:
            self.assertEqual(plan(contract(), 'onwer'), plan(contract(), 'off'))
        self.assertIn('OMNI_PLAN_DRIVEN', log.output[0])

    def test_what_a_member_says_is_what_its_check_said(self):
        acceptance = lambda **last: {'behavior_acceptance': {'last': last}}
        for stage, evidence, expected in (
                ('app_states', {'app_states': {'last': {'status': 'pass'}}}, True),
                ('app_states', {'app_states': {'last': {'status': 'fail', 'findings_total': 2}}}, False),
                ('app_states', {'app_states': {'last': {'status': 'NOT_RUN', 'reason': 'no page'}}}, None),
                ('app_states', {}, None),
                ('data', acceptance(covered_kinds=['data_create', 'data_read'], missing_kinds=[]), True),
                ('data', acceptance(covered_kinds=['data_read'], missing_kinds=['data_create']), False),
                ('data', acceptance(covered_kinds=['data_read'], missing_kinds=[]), None),
                ('data', {}, None)):
            with self.subTest((stage, evidence)):
                self.assertEqual(checked(stage, evidence)[0], expected)
        self.assertRaises(ValueError, checked, 'visual', {})


NAMES = {'preview': 'PreviewReadyExecutor', 'behavior': 'BehaviorAcceptanceExecutor', 'browser': 'BrowserFlowExecutor',
         'visual': 'VisualQAExecutor', 'auth': 'AuthFormExecutor', 'review': 'ProductReviewExecutor'}


class Together:
    """Counts the checks that are inside `with` at the same moment."""

    def __init__(self):
        self.lock, self.now, self.most, self.order = threading.Lock(), 0, 0, []

    def inside(self, name: str, seconds: float = 0.05):
        with self.lock:
            self.now, self.most = self.now + 1, max(self.most, self.now + 1)
            self.order.append(name)
        time.sleep(seconds)
        with self.lock:
            self.now -= 1


def group(work, *, runs_at_once=3, graph=None, only=tuple(NAMES), failing=()):
    """The real VerificationGroup over stub checks; `work(name)` is what a check does. With `graph`, the plan's runner."""
    told = {}

    def check(name):
        def go(self, *, repository, spec, report, **context):
            told[name] = context
            work(name)
            if name in failing:
                return ExecutionReport(False, (AcceptanceFailure(name.upper(), f'{name} failed at app.py:{len(name)}'),), name)
            return report
        return go
    threshold = SimpleNamespace(execute=lambda **kw: ExecutionReport(True, (), 'ok', 7),
                                **({} if runs_at_once is None else {'parallel_runs': runs_at_once}))
    made = VerificationGroup(threshold, [type(NAMES[n], (), {'check': check(n), 'group_context': n == 'review'})() for n in only])
    if graph is not None:
        made.stage_runner = PlanLayers(ExecutionGraph.from_dict(graph), threshold)
    return made, told


class TheLayer(unittest.TestCase):
    def run_group(self, work, **kw):
        made, told = group(work, graph=kw.pop('graph', None) or plan_graph(), **kw)
        report = made.execute(repository={}, spec=None)
        return report, made.stage_runner.last, told

    def test_independent_checks_run_together_after_the_preview_and_the_review_runs_last(self):
        seen = Together()
        report, last, told = self.run_group(seen.inside)
        self.assertTrue(report.passed)
        self.assertEqual((seen.most, at_once(last['checks']), last['width']), (3, 3, 3))
        self.assertEqual((seen.order[0], set(seen.order[1:4]), seen.order[4:]),
                         ('preview', {'behavior', 'browser', 'visual'}, ['auth', 'review']))
        by = {c['check']: c for c in last['checks']}
        self.assertEqual({c['task'] for c in last['checks']}, {'T07', 'T08', 'T09', 'T10', 'T15', None})
        self.assertLessEqual(by['PREVIEW']['ended_ms'], min(by[c]['started_ms'] for c in ('BEHAVIOR', 'BROWSER', 'VISUAL')))

    def test_never_more_at_a_time_than_the_sandbox_says_or_the_plan_allows(self):
        for declared, most in ((None, 1), (0, 1), (True, 1), ('3', 1), (1, 1), (2, 2), (50, 3)):
            with self.subTest(declared):
                seen = Together()
                _, last, _ = self.run_group(seen.inside, runs_at_once=declared)
                self.assertEqual((seen.most, last['width']), (most, most))
                if most == 1:
                    self.assertEqual(seen.order, list(NAMES))

    def test_the_plan_decides_what_is_independent(self):
        graph = plan_graph()
        next(t for t in graph['tasks'] if t['stage'] == 'browser')['dependencies'] = ['T08']
        seen = Together()
        self.run_group(seen.inside, graph=graph, only=('preview', 'behavior', 'browser'))
        self.assertEqual((seen.most, seen.order), (1, ['preview', 'behavior', 'browser']))

    def test_the_verdict_is_that_of_the_sequential_run_whatever_failed(self):
        names = [n for n in NAMES if n != 'auth']
        for failing in itertools.chain.from_iterable(itertools.combinations(names, k) for k in range(len(names) + 1)):
            with self.subTest(failing):
                one, told_one = group(lambda n: None, only=names, failing=failing)
                main = one.execute(repository={}, spec=None)
                for width in (1, 3):
                    many, told = group(lambda n: time.sleep(0.004 if n == 'behavior' else 0), only=names, failing=failing,
                                       graph=plan_graph(), runs_at_once=width)
                    self.assertEqual(many.execute(repository={}, spec=None), main)
                    self.assertEqual((many.group_failures, told['review']), (one.group_failures, told_one['review']))

    def test_a_stop_starts_no_other_check_and_ends_the_build_as_before(self):
        ran = []

        def work(name):
            ran.append(name)
            if name == 'behavior':
                raise BuildCancelled('stopped by its owner')
            time.sleep(0.1)
        with self.assertRaises(BuildCancelled):
            self.run_group(work, runs_at_once=2)
        self.assertNotIn('visual', ran)                  # it waited for a place
        self.assertNotIn('review', ran)

    def test_a_check_that_crashes_is_that_checks_failure_and_the_others_answer(self):
        def work(name):
            if name == 'browser':
                raise RuntimeError('the probe broke')
        report, _, _ = self.run_group(work)
        self.assertEqual([f.acceptance_id for f in report.failures], ['BROWSER_EXCEPTION'])


class OneBudget(unittest.TestCase):
    """Two checks of one layer call the model. The budget holds one reservation and a half: enough for both, one after the other."""

    def setUp(self):
        from tests import crash_resume_harness as H
        self.model, self.seen = H.ScriptedModel(), Together()
        self.addCleanup(self.model.close)
        self.enterContext(mock.patch.object(H, 'answer', lambda role, user: self.seen.inside('call', 0.15) or {'findings': []}))
        one_call = Decimal('0.0021')                    # what the gateway asks for each call below (0.002066), rounded up
        self.enterContext(mock.patch.object(H, 'LLM_BUDGET', one_call * 3 / 2))
        self.gateway = H.scripted_gateway(self.model.url)

    def test_two_checks_cannot_spend_the_same_reservation(self):
        self.two_checks_call_the_model(None)

    def test_the_builds_own_stop_hook_is_still_asked_before_each_call(self):
        asked = []
        self.two_checks_call_the_model(asked.append)
        self.assertEqual(len(asked), 2)

    def two_checks_call_the_model(self, hook):
        from omni_prod import routed_gateway as G
        gateway, reserved, authorize = self.gateway, [], G.authorize_model_call

        def slow_authorize(**kw):                       # the gateway's own check-then-add, with room for another thread
            left = kw['policy'].external_budget_usd - kw['state'].external_spend_usd
            time.sleep(0.05)
            reserved.append((kw['estimated_cost_usd'], left))
            authorize(**kw)
        gateway.before_call = hook
        rec = PlanBoundRecorder(object(), 'bld_1', plan=plan_graph(), enforce=True, owner_limits=True)
        errors = []

        def work(name):
            if name in ('behavior', 'visual'):
                try:
                    gateway.complete_json(system='s', user='u', max_tokens=1000)
                except Exception as exc:
                    errors.append(exc)
        made, _ = group(work, only=('preview', 'behavior', 'browser', 'visual'))
        engine = SimpleNamespace(executor=made, max_repair_rounds=3)
        rec.guard(engine)
        rec.bind(engine, gateway, guard=False)
        with mock.patch.object(G, 'authorize_model_call', slow_authorize):
            made.execute(repository={}, spec=None)
        self.assertEqual((errors, self.model.count()), ([], {'other': 2}))
        self.assertEqual(self.seen.most, 1)              # the second call waits until the first one's check has ended
        (asked, first), (asked_too, second) = reserved
        self.assertGreater(asked + asked_too, first)     # together they would have passed the budget
        self.assertLessEqual(asked_too, second)
        self.assertLess(second, first)                   # and it is authorized against what the first one left
        self.assertEqual(made.stage_runner.last['width'], 3)


if __name__ == '__main__':
    unittest.main()
