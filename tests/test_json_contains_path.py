"""expect_json_contains keys written as paths.

Root cause (rehearsal run 47589486113, 2026-12-06): step s_standings asserted {'[0].points': 3} on a correct app; the
runner compared the key as a literal, so the step failed, plan_floor protected the false assertion, and four repair
rounds broke rules.py. The fixture is the real response excerpt of that run.
"""
import json
import unittest

from omni_prod.web_saas_acceptance import HttpResponse, _assert_response, _json_contains, _validate_plan

STANDINGS = [
    {"team_id": 1, "name": "קבוצת בדיקה אלף", "played": 1, "won": 1, "drawn": 0, "lost": 0, "goals_for": 2,
     "goals_against": 1, "goal_difference": 1, "points": 3, "position": 1},
    {"team_id": 3, "name": "<b>חץ</b>", "played": 0, "won": 0, "drawn": 0, "lost": 0, "goals_for": 0,
     "goals_against": 0, "goal_difference": 0, "points": 0, "position": 2},
    {"team_id": 2, "name": "קבוצת בדיקה בית", "played": 1, "won": 0, "drawn": 0, "lost": 1, "goals_for": 1,
     "goals_against": 2, "goal_difference": -1, "points": 0, "position": 3},
]


def _step(expected):
    return {'expect_status': 200, 'expect_json_contains': expected}


def _resp(payload):
    return HttpResponse(200, {}, json.dumps(payload).encode())


class JsonContainsPathTests(unittest.TestCase):
    def test_the_failing_step_of_the_run_now_passes(self):
        self.assertTrue(_json_contains(STANDINGS, {'[0].points': 3}))
        self.assertIn('matched', _assert_response(_step({'[0].points': 3}), _resp(STANDINGS)))

    def test_a_wrong_value_at_the_path_fails(self):
        self.assertFalse(_json_contains(STANDINGS, {'[0].points': 4}))
        with self.assertRaises(AssertionError):
            _assert_response(_step({'[0].points': 4}), _resp(STANDINGS))

    def test_an_index_out_of_range_fails_closed(self):
        self.assertFalse(_json_contains(STANDINGS, {'[9].points': 3}))
        self.assertFalse(_json_contains(STANDINGS, {'[0].nope': 3}))

    def test_other_path_forms_resolve(self):
        data = {'items': [{'id': 7}]}
        for key in ('items[0].id', 'items.0.id', '$.items[0].id'):
            self.assertTrue(_json_contains(data, {key: 7}), key)
        self.assertTrue(_json_contains(STANDINGS, {'[-1].position': 3}))

    def test_several_keys_all_must_hold(self):
        self.assertTrue(_json_contains(STANDINGS, {'[0].points': 3, '[1].points': 0}))
        self.assertFalse(_json_contains(STANDINGS, {'[0].points': 3, '[1].points': 1}))

    def test_literal_behaviour_is_kept(self):
        self.assertTrue(_json_contains({'role': 'admin', 'a.b': 1}, {'role': 'admin'}))
        self.assertTrue(_json_contains({'a.b': 1}, {'a.b': 1}))          # a literal key with a dot still wins
        self.assertFalse(_json_contains({'role': 'user'}, {'role': 'admin'}))
        self.assertFalse(_json_contains({'role': 'admin'}, {'missing': 1}))
        self.assertFalse(_json_contains(STANDINGS, {'points': 3}))       # a plain key does not look inside a list

    def test_a_nested_path_under_a_literal_key(self):
        self.assertTrue(_json_contains({'data': STANDINGS}, {'data': {'[1].name': '<b>חץ</b>'}}))


class PlanValidatorPathKeyTests(unittest.TestCase):
    @staticmethod
    def _plan(expected):
        return [{'id': 'p', 'steps': [{'id': 's1', 'kind': 'data_read', 'acceptance_ids': ['A1'], 'method': 'GET',
                                       'path': '/api/standings', 'expect_status': 200,
                                       'expect_json_contains': expected}]}]

    def test_a_good_path_key_is_accepted(self):
        for key in ('[0].points', 'items[0].id', '$.a.b', 'points'):
            self.assertIsNone(_validate_plan(self._plan({key: 1}), {'A1'}), key)

    def test_an_unparseable_path_key_gets_an_actionable_error(self):
        for key in ('[0]..points', '[abc].x', 'items[0', 'a.', '$'):
            err = _validate_plan(self._plan({key: 1}), {'A1'})
            self.assertTrue(err and 's1' in err and key in err and '[0].points' in err, (key, err))

    def test_a_bad_nested_key_is_found(self):
        self.assertIn('[0]..x', _validate_plan(self._plan({'data': {'[0]..x': 1}}), {'A1'}) or '')


if __name__ == '__main__':
    unittest.main()
