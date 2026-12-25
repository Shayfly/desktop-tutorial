"""The team of a plan-driven build is chosen by the product (planning/team.py). No database and no provider. The worker's own
path is in tests/test_plan_drives_build_pg.py."""
import itertools
import os
import unittest
from unittest import mock

from omni_prod.intake import contract as C
from omni_prod.planning.architect import ChiefArchitect
from omni_prod.planning.contracts import plan_problems
from omni_prod.planning.graph import ExecutionGraph
from omni_prod.planning.team import checked
from omni_prod.pricing import OWNER_ACCOUNT_ID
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

    def test_no_product_loses_a_gate_of_mains_plan(self):
        """Every task of main's plan is in the team's plan as it is: agent, skills, checks, order, money and failure policy."""
        for family, complexity, languages in itertools.product(('website', 'web_app'), ('simple', 'standard', 'complex'),
                                                               (['en'], ['he'], ['ar', 'en'])):
            with self.subTest((family, complexity, languages)):
                c = contract(product_family=family, complexity=complexity, languages=languages)
                main, team = (plan(c, flag)['execution_graph'] for flag in ('off', 'owner'))
                self.assertEqual({t['stage'] for t in main['tasks']}, CORE)
                self.assertEqual(team['tasks'][:len(main['tasks'])], main['tasks'])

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
                ('app_states', {'app_states': {'last': {'status': 'pass', 'data_screens': 2}}}, True),
                ('app_states', {'app_states': {'last': {'status': 'pass', 'data_screens': 0}}}, None),
                ('rtl', {'rtl_verify': {'last': {'status': 'pass', 'findings': []}}}, True),
                ('rtl', {'rtl_verify': {'last': {'status': 'fail', 'findings': [{'kind': 'RTL_DOC_DIR'}]}}}, False),
                ('rtl', {'rtl_verify': {'last': {'status': 'NOT_RUN', 'reason': 'no report'}}}, None),
                ('rtl', {'rtl_verify': {'last': {'status': 'NOT_APPLICABLE'}}}, None),
                ('rtl', {'rtl_verify': {'last': None}}, None),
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


if __name__ == '__main__':
    unittest.main()
