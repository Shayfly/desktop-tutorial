"""omni_prod/build_cost_profile.py and scripts/build_cost_profile.py: one build's tokens, USD and seconds per stage.

The fixture has the shape of the real rows: task_attempts columns of attempt_ledger._COLUMNS (task_type, kind, attempt_seq,
selection_reason with the gateway's own marks: 'vision call', 'continuation #n of an answer cut at the output limit', 'effort=',
'price unknown (authorized at the stand-in)'), build_jobs columns and the evidence_json keys worker_tasks writes (repair_rounds,
repair_stop_reason, economics_settlement.cost_record.llm_known_usd -- the nested path worker_tasks stores and owner_costs reads), provider_usage_events columns (migration 017/048). No database is touched.
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT))

import build_cost_profile as S  # noqa: E402
from omni_prod.build_cost_profile import build_profile, render_text  # noqa: E402


def attempt(seq, task, tin, tout, metered, latency, *, kind='provider_call', reason='routed', reported=None, model='claude-sonnet-5-5',
            cached=None, outcome='ok'):
    return {'attempt_seq': seq, 'kind': kind, 'task_type': task, 'model': model, 'provider': 'anthropic', 'selection_reason': reason,
            'input_tokens': tin, 'output_tokens': tout, 'cached_tokens': cached, 'latency_ms': latency,
            'metered_cost_usd': metered, 'provider_reported_cost_usd': reported, 'outcome': outcome}


def verification(seq, latency):
    return attempt(seq, 'verification', None, None, None, latency, kind='verification', model=None)


ATTEMPTS = [
    attempt(1, 'architecture', 1000, 500, '0.010500', 20000),
    attempt(2, 'codegen', 4000, 8000, '0.132000', 90000),
    attempt(3, 'codegen', 6000, 2000, '0.048000', 30000,
            reason='routed; continuation #1 of an answer cut at the output limit; effort=high'),
    attempt(4, 'codegen', 500, 100, '0.003000', 5000, reported='0.004000'),     # provider-reported wins over metered
    verification(5, 12000),
    attempt(6, 'repair', 3000, 1500, '0.031500', 25000),
    verification(7, 15000),
    attempt(8, 'repair', 3500, 1000, '0.025500', 18000),
    attempt(9, 'repair', 800, 200, None, None, reason='routed; price unknown (authorized at the stand-in)', model='some-new-model'),
    attempt(10, 'review', 2000, 400, '0.012000', 9000, reason='routed; vision call (2 image(s))'),
]
USAGE = [
    {'provider': 'image-a', 'requirement_id': 'req_1', 'pricing_version': 'v1', 'estimated_cost_usd': '0.050000',
     'actual_cost_usd': '0.040000', 'computed_cost_usd': None},
    {'provider': 'image-b', 'requirement_id': 'req_2', 'pricing_version': 'unpriced:image-b', 'estimated_cost_usd': None,
     'actual_cost_usd': None, 'computed_cost_usd': None},
]
BUILD = {'id': 'bld_1', 'status': 'ready', 'repair_rounds': 2, 'started_at': '2026-12-19T10:00:00+00:00',
         'finished_at': '2026-12-19T10:09:30+00:00', 'build_seconds': 570,
         'evidence_json': {'repair_rounds': 2, 'repair_stop_reason': 'verified',
                           'economics_settlement': {'action': 'settled',
                                                    'cost_record': {'llm_known_usd': '0.263500', 'complete': False}}}}


class Pure(unittest.TestCase):
    def setUp(self):
        self.p = build_profile(BUILD, ATTEMPTS, USAGE)
        self.s = self.p['stages']

    def test_each_stage_sums_its_own_calls_and_keys(self):
        cg = self.s['codegen']
        self.assertEqual((cg['calls'], cg['input_tokens']['value'], cg['output_tokens']['value']), (3, 10500, 10100))
        self.assertEqual(cg['input_tokens']['source'], 'task_attempts.input_tokens')
        self.assertEqual(self.s['architecture']['cost_usd']['value'], Decimal('0.010500'))
        self.assertEqual(self.s['architecture']['seconds']['value'], Decimal('20'))

    def test_the_provider_reported_cost_wins_and_its_key_is_named(self):
        cost = self.s['codegen']['cost_usd']
        self.assertEqual(cost['value'], Decimal('0.132000') + Decimal('0.048000') + Decimal('0.004000'))
        self.assertIn('task_attempts.provider_reported_cost_usd', cost['source'])
        self.assertIn('task_attempts.metered_cost_usd', cost['source'])

    def test_a_missing_cost_is_not_recorded_never_zero_and_the_partial_sum_is_labelled(self):
        repair = self.s['repair']
        self.assertEqual(repair['calls'], 3)
        self.assertEqual((repair['cost_usd']['value'], repair['cost_usd']['known'], repair['cost_usd']['of']),
                         (Decimal('0.057000'), 2, 3))
        self.assertEqual((repair['seconds']['known'], repair['seconds']['of']), (2, 3))
        text = render_text(self.p)
        self.assertIn('partial: 2 of 3 calls', text)
        self.assertTrue(any('stage repair: cost recorded for 2 of 3 calls' in g for g in self.p['gaps']))

    def test_a_stage_with_nothing_recorded_prints_not_recorded(self):
        p = build_profile({'id': 'b'}, [attempt(1, 'codegen', None, None, None, None)])
        cg = p['stages']['codegen']
        for key in ('input_tokens', 'output_tokens', 'cost_usd', 'seconds'):
            self.assertIsNone(cg[key]['value'])
        self.assertIn('input_tokens=not recorded', render_text(p))
        self.assertIn('usd=not recorded', render_text(p))
        self.assertEqual(p['top_spenders'], [])
        self.assertIsNone(p['wall_seconds'])
        self.assertIsNone(p['repair_rounds']['value'])

    def test_a_continuation_is_one_call_counted_once_and_named(self):
        cg = self.s['codegen']
        self.assertEqual(cg['continuation_calls'], 1)
        self.assertEqual(cg['calls'], 3)                      # not 4: the continuation is already one of the three
        self.assertEqual(cg['output_tokens']['value'], 8000 + 2000 + 100)

    def test_the_repair_rounds_come_from_the_column_and_each_repair_call_lands_in_its_round(self):
        self.assertEqual((self.p['repair_rounds']['value'], self.p['repair_rounds']['source']), (2, 'build_jobs.repair_rounds'))
        detail = self.p['repair_round_detail']
        self.assertEqual({k: v['calls'] for k, v in detail.items()}, {'1': 1, '2': 2})
        self.assertEqual(self.s['repair']['rounds'], 2)
        self.assertEqual(self.p['verification']['runs'], 2)
        self.assertEqual(self.p['verification']['seconds']['value'], Decimal('27'))

    def test_the_vision_call_is_its_own_stage_and_images_have_cost_but_no_tokens(self):
        self.assertEqual(self.s['vision_checks']['calls'], 1)
        im = self.s['images']
        self.assertEqual((im['calls'], im['cost_usd']['value'], im['cost_usd']['known']), (2, Decimal('0.040000'), 1))
        self.assertIsNone(im['input_tokens']['value'])
        self.assertIsNone(im['seconds']['value'])

    def test_top_three_by_known_dollars_ranks_codegen_first(self):
        top = self.p['top_spenders']
        self.assertEqual([t['stage'] for t in top], ['codegen', 'repair', 'images'])
        self.assertEqual(len(top), 3)
        self.assertTrue(top[1]['partial'])

    def test_the_wall_time_is_the_whole_build_only_and_the_gap_is_named(self):
        self.assertEqual(self.p['wall_seconds']['value'], Decimal('570'))
        self.assertTrue(any(g.startswith('stage wall time') for g in self.p['gaps']))

    def test_the_cross_check_against_cost_record_flags_a_difference(self):
        rec = self.p['reconciliation']
        self.assertEqual(rec['ledger_llm_cost_usd']['value'], Decimal('0.263500'))      # 0.0105 + 0.184 + 0.057 + 0.012
        self.assertFalse(rec['differs'])
        other = json.loads(json.dumps(BUILD))
        other['evidence_json']['economics_settlement']['cost_record']['llm_known_usd'] = '9.000000'
        self.assertTrue(build_profile(other, ATTEMPTS, USAGE)['reconciliation']['differs'])

    def test_the_cost_record_is_read_from_the_nested_path_and_not_from_the_top_level(self):
        rec = self.p['reconciliation']
        self.assertEqual(rec['cost_record_llm_known_usd'], Decimal('0.263500'))
        self.assertIn('economics_settlement.cost_record', rec['source'])
        old_path = json.loads(json.dumps(BUILD))
        old_path['evidence_json'] = {'cost_record': {'llm_known_usd': '0.263500'}}      # the shape the writer never produces
        self.assertIsNone(build_profile(old_path, ATTEMPTS, USAGE)['reconciliation']['cost_record_llm_known_usd'])
        self.assertIn('not recorded', render_text(build_profile(old_path, ATTEMPTS, USAGE)))

    def test_a_continuation_adds_no_seconds_because_the_parent_latency_contains_it(self):
        rows = [attempt(1, 'codegen', 100, 50, '0.01', 60000),
                attempt(2, 'codegen', 100, 50, '0.01', 40000, reason='routed; continuation #1 of an answer cut at the output limit')]
        cg = build_profile({'id': 'b'}, rows)['stages']['codegen']
        self.assertEqual((cg['calls'], cg['continuation_calls']), (2, 1))
        self.assertEqual(cg['seconds']['value'], Decimal('60'))
        self.assertEqual(cg['cost_usd']['value'], Decimal('0.02'))               # money and tokens are the continuation's own
        self.assertEqual(cg['output_tokens']['value'], 100)

    def test_a_call_refused_before_any_service_is_not_a_call(self):
        refused = dict(attempt(1, 'codegen', None, None, None, None, outcome='error'), authorized_cost_usd='0')
        paid = dict(attempt(2, 'codegen', 100, 50, '0.01', 1000), authorized_cost_usd='0.05')
        failed_after_authorizing = dict(attempt(3, 'codegen', None, None, None, None, outcome='error'), authorized_cost_usd='0.05')
        cg = build_profile({'id': 'b'}, [refused, paid, failed_after_authorizing])['stages']['codegen']
        self.assertEqual((cg['calls'], cg['refused_calls']), (2, 1))
        self.assertEqual((cg['cost_usd']['known'], cg['cost_usd']['of']), (1, 2))   # the authorized-then-failed call stays unknown

    def test_an_unpriced_image_is_unknown_even_with_a_computed_value_but_an_actual_wins(self):
        unpriced = {'provider': 'p', 'pricing_version': 'unpriced:p', 'estimated_cost_usd': '0.05', 'actual_cost_usd': None,
                    'usage_json': {'computed_cost_usd': '0.03'}}
        with_actual = dict(unpriced, actual_cost_usd='0.02')
        priced_computed = {'provider': 'p', 'pricing_version': 'v1', 'estimated_cost_usd': '0.05', 'actual_cost_usd': None,
                           'usage_json': {'computed_cost_usd': '0.03'}}
        im = build_profile({'id': 'b'}, [], [unpriced, with_actual, priced_computed])['stages']['images']['cost_usd']
        self.assertEqual((im['value'], im['known'], im['of']), (Decimal('0.05'), 2, 3))

    def test_disagreeing_repair_rounds_are_reported_not_hidden(self):
        other = json.loads(json.dumps(BUILD))
        other['evidence_json']['repair_rounds'] = 5
        p = build_profile(other, ATTEMPTS, USAGE)
        self.assertEqual(p['repair_rounds']['value'], 2)
        self.assertTrue(any('repair rounds disagree' in g for g in p['gaps']))

    def test_input_rows_are_not_mutated(self):
        before = json.dumps(ATTEMPTS, sort_keys=True)
        build_profile(BUILD, ATTEMPTS, USAGE)
        self.assertEqual(json.dumps(ATTEMPTS, sort_keys=True), before)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.last = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append((sql, params))
        self.conn.events.append(('execute', sql))
        self.last = sql

    def fetchall(self):
        if 'FROM build_jobs' in self.last:
            b = BUILD
            return [(b['id'], b['status'], b['repair_rounds'], b['started_at'], b['finished_at'], b['build_seconds'], b['evidence_json'])]
        if 'FROM task_attempts' in self.last:
            return [tuple(a.get(c) for c in S.ATTEMPT_COLS) for a in ATTEMPTS]
        if 'FROM provider_usage_events' in self.last:
            return [tuple(u.get(c) for c in S.USAGE_COLS) for u in USAGE]
        return []


class FakeConn:
    def __init__(self):
        self.statements, self.events, self._read_only = [], [], False

    @property
    def read_only(self):
        return self._read_only

    @read_only.setter
    def read_only(self, value):
        self._read_only = value
        self.events.append(('read_only', value))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return FakeCursor(self)


class Script(unittest.TestCase):
    def _run(self, argv, **kw):
        out = io.StringIO()
        return S.run(argv, out=out, **kw), out.getvalue()

    def test_the_file_mode_needs_no_database_and_prints_every_number_with_its_source(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / 'b.json'
            f.write_text(json.dumps({'build': BUILD, 'attempts': ATTEMPTS, 'usage': USAGE}))
            code, text = self._run(['--input', str(f)], environ={})
        self.assertEqual(code, 0)
        self.assertIn('top 3 spenders', text)
        self.assertIn('[task_attempts.input_tokens]', text)
        self.assertIn('not recorded', text)

    def test_the_database_mode_refuses_without_the_owners_words_and_without_a_url(self):
        calls = []
        code, _ = self._run(['--build-id', 'bld_1'], environ={'OMNI_DATABASE_URL': 'postgres://x'}, connect=lambda *a, **k: calls.append(1))
        self.assertEqual(code, 2)
        code, _ = self._run(['--build-id', 'bld_1', '--owner-approved', 'yes 2026-12-20'], environ={}, connect=lambda *a, **k: calls.append(1))
        self.assertEqual(code, 2)
        self.assertEqual(calls, [])

    def test_the_database_mode_reads_one_build_in_a_read_only_connection_and_prints_the_approval(self):
        conn = FakeConn()
        code, text = self._run(['--build-id', 'bld_1', '--owner-approved', 'ok, 2026-12-20'],
                               environ={'OMNI_DATABASE_URL': 'postgres://x'}, connect=lambda *a, **k: conn)
        self.assertEqual(code, 0)
        self.assertTrue(conn.read_only)
        self.assertTrue(text.startswith('# owner approval: ok, 2026-12-20'))
        selects = [s for s, _ in conn.statements if s.lstrip().upper().startswith('SELECT')]
        self.assertEqual(len(selects), 3)
        self.assertTrue(all(p == ('bld_1',) for s, p in conn.statements if s.lstrip().upper().startswith('SELECT')))
        for sql in (S.BUILD_SQL, S.ATTEMPTS_SQL, S.USAGE_SQL):
            self.assertNotRegex(sql.upper(), r'\b(INSERT|UPDATE|DELETE|ALTER|DROP|CREATE|TRUNCATE)\b')
        self.assertIn('economics_settlement', S.BUILD_SQL)
        self.assertNotIn('prompt', ' '.join(selects).lower())
        self.assertNotIn('user_id', ' '.join(selects).lower())

    def test_the_connection_is_read_only_before_the_first_statement_and_has_a_timeout(self):
        conn = FakeConn()
        self._run(['--build-id', 'bld_1', '--owner-approved', 'ok'], environ={'OMNI_DATABASE_URL': 'postgres://x'}, connect=lambda *a, **k: conn)
        self.assertEqual(conn.events[0], ('read_only', True))               # before ANY statement
        self.assertEqual(conn.events[1][0], 'execute')
        self.assertRegex(conn.events[1][1], r'^SET LOCAL statement_timeout = \d+$')

    def test_exactly_one_source_is_required(self):
        with self.assertRaises(SystemExit):
            S.parse([])
        with self.assertRaises(SystemExit):
            S.parse(['--input', 'a', '--build-id', 'b'])

    def test_json_output_round_trips(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / 'b.json'
            f.write_text(json.dumps({'build': BUILD, 'attempts': ATTEMPTS}))
            code, text = self._run(['--input', str(f), '--json'], environ={})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)['stages']['codegen']['calls'], 3)


if __name__ == '__main__':
    unittest.main()
