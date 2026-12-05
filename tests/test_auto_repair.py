"""The automatic repair agent (owner 2026-12-05, cap $70): what it repairs, what it leaves to people, and the money."""
import unittest

from scripts import auto_repair as a


class WhatIsRepaired(unittest.TestCase):
    def test_a_code_failure_is_repaired(self):
        self.assertEqual(a.classify('verification_failed'), 'repair')

    def test_the_customer_or_the_owner_is_not_a_code_repair(self):
        for code in ('rights_gate_not_clear', 'infrastructure_not_configured', 'model_unavailable'):
            self.assertEqual(a.classify(code), 'skip', code)

    def test_an_unknown_code_fails_loudly(self):
        with self.assertRaises(ValueError):
            a.classify('something_new')
        with self.assertRaises(ValueError):
            a.classify(None)

    def test_the_two_lists_do_not_overlap(self):
        self.assertFalse(a.REPAIRABLE & a.NOT_REPAIRABLE)


class Money(unittest.TestCase):
    def test_the_cap_is_the_owners_hundred_dollars_for_both_agents(self):
        self.assertEqual(a.TOTAL_CAP_USD, 100.0)

    def test_spent_sums_every_ledger_line(self):
        self.assertEqual(a.spent(['cost_usd=1.5000 build=bld_x run=1', 'cost_usd=2.25 build=bld_y run=2\n', 'chat']), 3.75)

    def test_a_run_starts_only_while_a_reserve_is_left(self):
        self.assertTrue(a.may_start(0))
        self.assertTrue(a.may_start(a.TOTAL_CAP_USD - a.RUN_RESERVE_USD))
        self.assertFalse(a.may_start(a.TOTAL_CAP_USD - a.RUN_RESERVE_USD + 0.01))
        self.assertFalse(a.may_start(a.TOTAL_CAP_USD + 5))

    def test_the_cost_is_read_from_the_execution_file(self):
        self.assertEqual(a.run_cost([{'type': 'system'}, {'type': 'result', 'total_cost_usd': 0.83}]), 0.83)

    def test_the_owner_is_told_when_the_cap_stops_the_agent(self):
        text = a.cap_notice(69.5)
        self.assertTrue(text.startswith('@Shayfly '))
        self.assertIn(a.CAP_NOTICE, text)
        self.assertIn('$69.50 of $100', text)
        self.assertNotIn(a.CAP_NOTICE, a.cap_notice(1).replace(a.CAP_NOTICE, ''))

    def test_only_code_and_tests_may_change(self):
        self.assertEqual(a.outside_allowed(['omni_prod/x.py', 'tests/test_x.py']), [])
        self.assertEqual(a.outside_allowed(['.github/é.yml', 'tests/negative_controls/x.json', 'CLAUDE.md']),
                         ['.github/é.yml', 'tests/negative_controls/x.json', 'CLAUDE.md'])

    def test_a_task_comes_only_from_the_owner_and_only_once(self):
        issues = [{'number': 7, 'title': 'b', 'user': {'login': 'Shayfly'}},
                  {'number': 5, 'title': 'a', 'user': {'login': 'Shayfly'}},
                  {'number': 6, 'title': 'evil', 'user': {'login': 'someone'}},
                  {'number': 8, 'title': 'pr', 'user': {'login': 'Shayfly'}, 'pull_request': {}}]
        self.assertEqual([i['number'] for i in a.owner_tasks(issues, set())], [5, 7])
        self.assertEqual([i['number'] for i in a.owner_tasks(issues, a.ledger_builds(['cost_usd=1 build=task-5 run=1']))], [7])

    def test_a_charged_build_is_not_taken_again(self):
        bid = 'bld_' + 'a' * 32
        self.assertEqual(a.ledger_builds([f'cost_usd=3.0000 build={bid} run=9']), {bid})

    def test_a_nan_or_negative_cost_counts_the_reserve(self):
        self.assertEqual(a.run_cost([{'type': 'result', 'total_cost_usd': float('nan')}]), a.RUN_RESERVE_USD)
        self.assertEqual(a.run_cost([{'type': 'result', 'total_cost_usd': -1.0}]), a.RUN_RESERVE_USD)

    def test_an_unreadable_cost_counts_the_reserve(self):
        self.assertEqual(a.run_cost([{'type': 'assistant'}]), a.RUN_RESERVE_USD)
        self.assertEqual(a.run_cost({}), a.RUN_RESERVE_USD)


if __name__ == '__main__':
    unittest.main()
