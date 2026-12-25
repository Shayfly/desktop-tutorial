"""Track E04: quality, time, attempts and cost per COMPLETED task, per model and type of task (omni_prod/model_quality.py), and the
offline script over exported evidence. The rows here have the ledger's own fields; the rows a real gateway and a real recorder
write, read back from PostgreSQL by the owner's page and by the export, are in tests/test_owner_costs_pg.py."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from omni_prod.model_quality import COLUMNS, quality_report, render_html, report_from_rows, work_units
from scripts import model_quality_report as script


def call(task, model, cost='0.01', ms=1000, outcome='ok', trace='t1', reason='', **extra):
    return {'trace_id': trace, 'kind': 'provider_call', 'task_type': task, 'model': model, 'selection_reason': reason,
            'outcome': outcome, 'latency_ms': ms, 'metered_cost_usd': cost, **extra}


def check(kind='PASS', review=False, trace='t1'):
    return {'trace_id': trace, 'kind': 'verification', 'task_type': 'verification', 'model': 'sandbox', 'outcome': 'ok',
            'latency_ms': 5000, 'verification_class': kind, 'reviewer_return': review}


FAIL = 'REPAIRABLE_FAIL'


def rows_of(report, stage):
    return {r['model']: r for r in report['per_model_task'] if r['stage'] == stage}


class WorkUnits(unittest.TestCase):
    def results(self, rows):
        return [(u['stage'], u['model'], u['result']) for u in work_units(rows)]

    def test_each_task_is_judged_by_the_check_that_follows_it(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL), call('repair', 'b'), call('review', 'r'),
                                       check(FAIL, review=True), call('repair', 'c'), check()]),
                         [('codegen', 'a', 'failed_check'), ('review', 'r', None), ('repair', 'b', 'returned_by_review'),
                          ('repair', 'c', 'passed')])

    def test_a_fallback_is_one_task_of_the_model_that_answered_and_carries_both_costs(self):
        unit, = work_units([call('codegen', 'a', '0.02', 100, 'error'), call('codegen', 'b', '0.03', 200), check()])
        self.assertEqual((unit['model'], unit['calls'], str(unit['cost']), unit['ms']), ('b', 2, '0.05', 300))

    def test_a_continuation_adds_its_cost_and_not_its_time_nor_a_task(self):
        more = 'continuation #1 of attempt 0'
        unit, = work_units([call('codegen', 'a', '0.02', 100), call('codegen', 'a', '0.01', 60, reason=more), check()])
        self.assertEqual((unit['calls'], str(unit['cost']), unit['ms']), (2, '0.03', 100))
        unit, = work_units([call('review', 'r', '0.02', 100), call('review', 'r', '0.01', 60, reason=more)])
        self.assertEqual((unit['calls'], str(unit['cost']), unit['ms']), (2, '0.03', 100))

    def test_a_broken_check_is_no_verdict_until_it_runs_again(self):
        broke = [call('codegen', 'a'), check('RETRYABLE_FAIL')]
        self.assertEqual(self.results(broke), [('codegen', 'a', 'check_broke')])
        self.assertEqual(self.results(broke + [check()]), [('codegen', 'a', 'passed')])
        self.assertEqual(self.results(broke + [call('repair', 'b'), check()]),       # new work: the pass is the new work's
                         [('codegen', 'a', 'check_broke'), ('repair', 'b', 'passed')])

    def test_a_restarted_worker_judges_the_work_left_unchecked(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL, trace='t2')]), [('codegen', 'a', 'failed_check')])
        self.assertEqual(self.results([call('codegen', 'a'), call('codegen', 'b', trace='t2'), check(trace='t2')]),
                         [('codegen', 'a', 'not_checked'), ('codegen', 'b', 'passed')])

    def test_a_verdict_already_given_is_not_overwritten_by_a_later_check(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL), check()]), [('codegen', 'a', 'failed_check')])

    def test_no_answer_and_a_refused_call(self):
        self.assertEqual(self.results([call('codegen', 'a', outcome='error'), check()]), [('codegen', 'a', 'no_answer')])
        self.assertEqual(self.results([call('codegen', 'a', None, outcome='error', authorized_cost_usd=None)]), [])
        # an answer that was authorized and lost may have been billed: it is counted
        self.assertEqual(self.results([call('codegen', 'a', None, outcome='error', authorized_cost_usd='0.2')]),
                         [('codegen', 'a', 'no_answer')])

    def test_a_verification_without_a_class_is_not_a_pass(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(None)]), [('codegen', 'a', 'not_checked')])


class Report(unittest.TestCase):
    def test_cost_and_time_are_per_completed_task_and_include_the_failed_ones(self):
        report = quality_report({
            'b1': ('ready', [call('codegen', 'a', '0.10', 1000), check(FAIL), call('repair', 'a', '0.02', 2000), check(FAIL, True),
                             call('repair', 'a', '0.04', 4000), check()]),
            'b2': ('failed', [call('codegen', 'a', '0.30', 3000), check(FAIL)])})
        repair, codegen = rows_of(report, 'repair')['a'], rows_of(report, 'codegen')['a']
        self.assertEqual((repair['tasks'], repair['completed'], repair['judged'], repair['pass_rate']), (2, 1, 2, 0.5))
        self.assertEqual((repair['cost_per_completed_usd'], repair['seconds_per_completed']), ('0.060000', 6.0))
        self.assertEqual((repair['results']['returned_by_review'], repair['results']['failed_check']), (1, 0))
        self.assertEqual((codegen['cost_per_completed_usd'], codegen['pass_rate'], codegen['known_cost_usd']), (None, 0.0, '0.400000'))
        writer, = report['per_writer']
        self.assertEqual((writer['products'], writer['passed'], writer['passed_first_check'], writer['repairs_per_product'],
                          writer['cost_per_completed_usd']), (2, 1, 0, 1.0, '0.460000'))

    def test_an_unknown_cost_makes_the_figure_a_minimum_and_never_a_zero(self):
        report = quality_report({'b': ('ready', [call('codegen', 'a', '0.10'), call('codegen', 'a', None), check()])})
        row = rows_of(report, 'codegen')['a']
        self.assertEqual((row['cost_complete'], row['cost_per_completed_usd']), (False, '0.100000'))
        self.assertIn('cost at least $0.100000', script.render(report))
        self.assertIn('לפחות $0.1000', render_html(report))

    def test_the_providers_own_cost_wins_and_the_authorized_amount_is_never_a_cost(self):
        report = quality_report({'b': ('ready', [
            call('codegen', 'a', '0.10', provider_reported_cost_usd='0.07', authorized_cost_usd='9'),
            call('codegen', 'a', None, authorized_cost_usd='9'), check()])})
        self.assertEqual(rows_of(report, 'codegen')['a']['known_cost_usd'], '0.070000')

    def test_a_broken_check_is_left_out_of_the_pass_rate(self):
        report = quality_report({'b': ('failed', [call('codegen', 'a'), check('RETRYABLE_FAIL')])})
        row = rows_of(report, 'codegen')['a']
        self.assertEqual((row['judged'], row['pass_rate'], row['results']['check_broke']), (0, None, 1))
        self.assertIn('passed not judged', script.render(report))

    def test_a_stage_without_a_check_is_never_called_passed(self):
        report = quality_report({'b': ('ready', [call('architecture', 'a'), call('architecture', 'a', outcome='error'), check()])})
        row = rows_of(report, 'architecture')['a']
        self.assertEqual((row['judged_by'], row['tasks'], row['completed'], row['pass_rate'], row['cost_per_completed_usd']),
                         ('answer only', 2, 1, None, '0.020000'))

    def test_an_unfinished_build_and_one_without_calls_are_counted_and_left_out(self):
        report = quality_report({'b': ('testing', [call('codegen', 'a')]), 'c': ('failed', []), 'd': (None, [])})
        self.assertEqual((report['builds'], report['unfinished_builds'], report['builds_without_calls'], report['per_model_task']),
                         (0, 2, 1, []))

    def test_rows_from_the_database_keep_their_build(self):
        def row(build, r):
            return tuple({**r, 'build_id': build, 'attempt_seq': 0}.get(k) for k in COLUMNS)
        report = report_from_rows({'b1': 'ready', 'b2': 'ready'},
                                  [row('b1', call('codegen', 'a')), row('b2', check())])
        self.assertEqual(rows_of(report, 'codegen')['a']['results']['not_checked'], 1)     # another build's pass judges nothing

    def test_the_page_escapes_a_model_name_and_is_empty_without_a_report(self):
        page = render_html(quality_report({'b': ('ready', [call('codegen', '<b>x</b>'), check()])}))
        self.assertIn('&lt;b&gt;x&lt;/b&gt;', page)
        self.assertNotIn('<b>x</b>', page)
        self.assertEqual(render_html(None), '')


class Script(unittest.TestCase):
    def run_script(self, files, *args):
        with tempfile.TemporaryDirectory() as folder:
            for name, data in files.items():
                pathlib.Path(folder, name).write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = script.main([folder, *args])
        return code, out.getvalue(), err.getvalue()

    GOOD = {'build': {'id': 'bld_1', 'status': 'ready'}, 'model_attempts': [call('codegen', 'a', '0.10'), check()]}

    def test_it_reads_the_exported_files(self):
        code, out, err = self.run_script({'a.json': self.GOOD}, '--json')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(rows_of(json.loads(out), 'codegen')['a']['cost_per_completed_usd'], '0.100000')

    def test_a_file_it_cannot_use_is_named_and_the_exit_code_says_so(self):
        code, out, err = self.run_script({'a.json': self.GOOD, 'again.json': self.GOOD, 'broken.json': '{',
                                          'old.json': {'build': {'id': 'bld_2', 'status': 'ready'}}, 'other.json': [1]}, '--json')
        self.assertEqual((code, json.loads(out)['files_not_used'], json.loads(out)['builds']), (1, 4, 1))
        for reason in ('already read', 'broken.json', 'no model_attempts', 'not an evidence export'):
            self.assertIn(reason, err)

    def test_nothing_to_read_is_not_an_empty_report(self):
        self.assertEqual(self.run_script({})[:2], (2, ''))


if __name__ == '__main__':
    unittest.main()
