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


class EmptyObjectTests(unittest.TestCase):
    """{} means "an object", as before the path keys: main failed {'data': {}} against {'data': null}."""

    def test_an_empty_expected_object_matches_only_an_object(self):
        for actual in (None, [], [1], 'x', '', 0, 5, True):
            self.assertFalse(_json_contains(actual, {}), repr(actual))
        self.assertTrue(_json_contains({}, {}))
        self.assertTrue(_json_contains({'a': 1}, {}))

    def test_nested(self):
        for bad in ({'data': None}, {'data': []}, {'data': 'x'}, {'data': 3}, {}):
            self.assertFalse(_json_contains(bad, {'data': {}}), repr(bad))
        self.assertTrue(_json_contains({'data': {}}, {'data': {}}))
        self.assertTrue(_json_contains({'data': {'a': 1}}, {'data': {}}))
        self.assertFalse(_json_contains(STANDINGS, {'[0].nope': {}}))
        self.assertFalse(_json_contains({'d': None}, {'$.d': {}}))

    def test_through_the_step_assertion(self):
        with self.assertRaises(AssertionError):
            _assert_response(_step({'data': {}}), _resp({'data': None}))
        _assert_response(_step({'data': {}}), _resp({'data': {}}))


class DollarAndWhitespaceTests(unittest.TestCase):
    def test_a_bare_dollar_key_is_literal_only(self):
        self.assertFalse(_json_contains({'foo': 1}, {'$foo': 1}))
        self.assertFalse(_json_contains({'foo': {'bar': 1}}, {'$foo.bar': 1}))
        self.assertTrue(_json_contains({'$foo': 1}, {'$foo': 1}))
        self.assertTrue(_json_contains({'foo': {'bar': 1}}, {'$.foo.bar': 1}))
        self.assertTrue(_json_contains(STANDINGS, {'$[0].points': 3}))

    def test_white_space_around_a_segment_does_not_resolve(self):
        for key in (' [0].points', '[0]. points', '[0].points ', '[0] .points', 'a . b'):
            data = STANDINGS if key.strip().startswith('[') else {'a': {'b': 1}}
            wanted = 3 if key.strip().startswith('[') else 1
            self.assertFalse(_json_contains(data, {key: wanted}), repr(key))
        self.assertTrue(_json_contains({'first name': {'x': 1}}, {'first name.x': 1}))   # a space INSIDE a name is fine


class PlanValidatorPathKeyTests(unittest.TestCase):
    """The validator does not know which keys the app returns, and at run time a literal key wins, so it must not
    refuse a key main accepted (filter[status], page[size], tags[], e.g.). Fail-closed is the runtime's job, and its
    failure message names a path-shaped key that cannot parse."""

    @staticmethod
    def _plan(expected):
        return [{'id': 'p', 'steps': [{'id': 's1', 'kind': 'data_read', 'acceptance_ids': ['A1'], 'method': 'GET',
                                       'path': '/api/standings', 'expect_status': 200,
                                       'expect_json_contains': expected}]}]

    def test_literal_looking_keys_are_accepted(self):
        for key in ('filter[status]', 'page[size]', 'tags[]', 'e.g.', '[0].points', 'items[0].id', '$.a.b', 'points',
                    '[0]..points', '$'):
            self.assertIsNone(_validate_plan(self._plan({key: 1}), {'A1'}), key)

    def test_such_a_key_still_works_as_a_literal_at_run_time(self):
        self.assertTrue(_json_contains({'filter[status]': 'on', 'tags[]': 1, 'e.g.': 2},
                                       {'filter[status]': 'on', 'tags[]': 1, 'e.g.': 2}))

    def test_an_unparseable_path_key_never_resolves_and_the_failure_names_it(self):
        for key in ('[0]..points', '[abc].x', 'items[0', 'a.'):
            self.assertFalse(_json_contains(STANDINGS, {key: 3}), key)
            with self.assertRaises(AssertionError) as cm:
                _assert_response(_step({key: 3}), _resp(STANDINGS))
            text = str(cm.exception)
            self.assertTrue(key in text and 'does not parse' in text and '[0].points' in text, (key, text))

    def test_a_bad_nested_key_is_named(self):
        with self.assertRaises(AssertionError) as cm:
            _assert_response(_step({'data': {'[0]..x': 1}}), _resp({'data': [{'x': 1}]}))
        self.assertIn('does not parse', str(cm.exception))

    def test_a_parseable_missing_path_gets_no_parse_hint(self):
        with self.assertRaises(AssertionError) as cm:
            _assert_response(_step({'[9].points': 3}), _resp(STANDINGS))
        self.assertNotIn('does not parse', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
