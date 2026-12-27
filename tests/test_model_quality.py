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

from omni_prod.model_quality import COLUMNS, quality_report, render_html, rounds_of, report_from_rows, work_units
from scripts import model_quality_report as script


def call(task, model, cost='0.01', ms=1000, outcome='ok', trace='t1', reason='', **extra):
    return {'trace_id': trace, 'kind': 'provider_call', 'task_type': task, 'model': model, 'selection_reason': reason,
            'outcome': outcome, 'latency_ms': ms, 'metered_cost_usd': cost, **extra}


def check(kind='PASS', trace='t1'):
    """The ledger's row of one verification run: what the chain INSIDE the outer gates said."""
    return {'trace_id': trace, 'kind': 'verification', 'task_type': 'verification', 'model': 'sandbox', 'outcome': 'ok',
            'latency_ms': 5000, 'verification_class': kind}


def rnd(*failing, decision=None):
    """One entry of round_snapshots (worker_tasks.install_round_snapshots): the engine's own decision after every gate."""
    return {'round': 0, 'decision': decision or ('adopted' if failing else 'passed'), 'failing': list(failing), 'failing_all': list(failing)}


FAIL = 'REPAIRABLE_FAIL'
OK = rnd()


def rows_of(report, stage):
    return {r['model']: r for r in report['per_model_task'] if r['stage'] == stage}


class WorkUnits(unittest.TestCase):
    def results(self, rows, *rounds):
        return [(u['stage'], u['model'], u['result']) for u in work_units(rows, rounds)]

    def test_each_task_is_judged_by_the_round_that_follows_it(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL), call('repair', 'b'), call('review', 'r'),
                                       check(FAIL), call('repair', 'c'), check()], rnd('A1'), rnd('REVIEW'), OK),
                         [('codegen', 'a', 'failed_check'), ('review', 'r', None), ('repair', 'b', 'returned_by_review'),
                          ('repair', 'c', 'passed')])

    def test_a_round_an_outer_gate_refused_is_not_a_pass_though_the_ledger_row_says_so(self):
        self.assertEqual(self.results([call('codegen', 'a'), check('PASS')], rnd('gate-G10-copy_placeholder')),
                         [('codegen', 'a', 'failed_check')])

    def test_what_refused_the_round(self):
        for failing, result in ((('REVIEW',), 'returned_by_review'), (('DESIGN', 'REVIEW'), 'returned_by_review'),
                                (('A1', 'REVIEW'), 'failed_check'), (('PREVIEW_EXCEPTION',), 'check_broke'),
                                (('VISUAL_UNVERIFIED', 'ALSO_FAILING'), 'check_broke'), (('VISUAL_UNVERIFIED', 'A1'), 'failed_check'),
                                (('VISUAL_UNVERIFIED', 'REVIEW'), 'returned_by_review')):
            self.assertEqual(self.results([call('codegen', 'a'), check(FAIL)], rnd(*failing)), [('codegen', 'a', result)], failing)
        silent = rnd(decision='initial')              # a failed round that names nothing is a failed round
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL)], silent), [('codegen', 'a', 'failed_check')])

    def test_what_a_reviewer_sends_back_after_the_checks_passed_was_returned(self):
        rows = [call('codegen', 'a'), check(), call('review', 'r'), call('repair', 'b'), check()]
        want = [('codegen', 'a', 'returned_by_review'), ('review', 'r', None), ('repair', 'b', 'passed')]
        self.assertEqual(self.results(rows, OK, OK), want)
        self.assertEqual(self.results(rows[:-1], OK), want[:2] + [('repair', 'b', 'failed_check')])      # a return that changed nothing
        # newer code refused the version that had passed: the repair answers that check, not a reviewer
        self.assertEqual(self.results([call('codegen', 'a'), check(), check(FAIL, 't2'), call('repair', 'b', trace='t2'), check(trace='t2')],
                                      OK, rnd('A1'), OK), [('codegen', 'a', 'passed'), ('repair', 'b', 'passed')])

    def test_a_last_repair_that_changed_nothing_failed_and_keeps_its_cost(self):
        rows = [call('codegen', 'a'), check(FAIL), call('repair', 'b', '0.04')]
        self.assertEqual(self.results(rows, rnd('A1'))[-1], ('repair', 'b', 'failed_check'))
        self.assertEqual(self.results(rows)[-1], ('repair', 'b', 'not_judged'))                   # a stopped build stores no rounds
        good = ('ready', [call('codegen', 'a'), check(FAIL), call('repair', 'b', '0.04'), check()], [rnd('A1'), OK])
        row = rows_of(quality_report({'b1': good, 'b2': ('failed', rows, [rnd('A1')])}), 'repair')['b']
        self.assertEqual((row['pass_rate'], row['cost_per_completed_usd']), (0.5, '0.080000'))

    def test_a_damaged_record_is_not_judged_and_never_an_error(self):
        for rounds in (5, 'x', {'round': 0}, [1], None):
            self.assertEqual([u['result'] for u in work_units([call('codegen', 'a'), check()], rounds)], ['not_judged'], rounds)
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL)], {'decision': 'adopted', 'failing': 5}),
                         [('codegen', 'a', 'failed_check')])
        self.assertEqual([rounds_of(e) for e in ([1], 5, 'x', None, {}, {'round_snapshots': [OK]})], [None] * 5 + [[OK]])

    def test_when_the_two_records_do_not_match_nothing_is_guessed(self):
        rows = [call('codegen', 'a'), check(FAIL), call('repair', 'b'), check()]
        want = [('codegen', 'a', 'not_judged'), ('repair', 'b', 'not_judged')]
        for rounds in ((), (rnd('A1'),), (rnd('A1'), OK, OK), (OK, OK)):      # none, one lost, one too many, a pass over a failure
            self.assertEqual(self.results(rows, *rounds), want, rounds)

    def test_a_fallback_is_one_task_of_the_model_that_answered_and_carries_both_costs(self):
        unit, = work_units([call('codegen', 'a', '0.02', 100, 'error'), call('codegen', 'b', '0.03', 200), check()], [OK])
        self.assertEqual((unit['model'], unit['calls'], str(unit['cost']), unit['ms']), ('b', 2, '0.05', 300))

    def test_a_continuation_adds_its_cost_and_not_its_time_nor_a_task(self):
        more = 'continuation #1 of attempt 0'
        unit, = work_units([call('codegen', 'a', '0.02', 100), call('codegen', 'a', '0.01', 60, reason=more), check()], [OK])
        self.assertEqual((unit['calls'], str(unit['cost']), unit['ms']), (2, '0.03', 100))
        unit, = work_units([call('review', 'r', '0.02', 100), call('review', 'r', '0.01', 60, reason=more)])
        self.assertEqual((unit['calls'], str(unit['cost']), unit['ms']), (2, '0.03', 100))

    def test_a_restarted_worker_judges_stored_code_and_never_a_lost_repair(self):
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL, trace='t2')], rnd('A1')), [('codegen', 'a', 'failed_check')])
        self.assertEqual(self.results([call('codegen', 'a'), call('codegen', 'b', trace='t2'), check(trace='t2')], OK),
                         [('codegen', 'a', 'not_judged'), ('codegen', 'b', 'passed')])
        # the repair was never stored: the next worker's check ran on the version before it
        self.assertEqual(self.results([call('codegen', 'a'), check(FAIL), call('repair', 'b'), check(trace='t2')], rnd('A1'), OK),
                         [('codegen', 'a', 'failed_check'), ('repair', 'b', 'not_judged')])

    def test_no_answer_and_a_refused_call(self):
        self.assertEqual(self.results([call('codegen', 'a', outcome='error'), check()], OK), [('codegen', 'a', 'no_answer')])
        self.assertEqual(self.results([call('codegen', 'a', None, outcome='error', authorized_cost_usd=None)]), [])
        # a call that was authorized and lost may have been billed: it is counted
        self.assertEqual(self.results([call('codegen', 'a', None, outcome='error', authorized_cost_usd='0.2')]),
                         [('codegen', 'a', 'no_answer')])


class Report(unittest.TestCase):
    def test_cost_and_time_are_per_completed_task_and_include_the_failed_ones(self):
        report = quality_report({
            'b1': ('ready', [call('codegen', 'a', '0.10', 1000), check(FAIL), call('repair', 'a', '0.02', 2000), check(FAIL),
                             call('repair', 'a', '0.04', 4000), check()], [rnd('A1'), rnd('REVIEW'), OK]),
            'b2': ('failed', [call('codegen', 'a', '0.30', 3000), check(FAIL)], [rnd('A1')])})
        repair, codegen = rows_of(report, 'repair')['a'], rows_of(report, 'codegen')['a']
        self.assertEqual((repair['tasks'], repair['completed'], repair['judged'], repair['pass_rate']), (2, 1, 2, 0.5))
        self.assertEqual((repair['cost_per_completed_usd'], repair['seconds_per_completed']), ('0.060000', 6.0))
        self.assertEqual((repair['results']['returned_by_review'], repair['results']['failed_check']), (1, 0))
        self.assertEqual((codegen['cost_per_completed_usd'], codegen['pass_rate'], codegen['known_cost_usd']), (None, 0.0, '0.400000'))
        writer, = report['per_writer']
        self.assertEqual((writer['products'], writer['ready'], writer['passed_first_check'], writer['repairs_per_product'],
                          writer['cost_per_completed_usd']), (2, 1, 0, 1.0, '0.460000'))

    def test_a_product_is_ready_only_when_its_build_is(self):
        def writer(status, *rounds):
            return quality_report({'b': (status, [call('codegen', 'a'), check()], list(rounds))})['per_writer'][0]
        ready = writer('ready', OK)
        self.assertEqual((ready['ready'], ready['passed_first_check'], ready['first_check_unknown']), (1, 1, 0))
        failed = writer('failed', OK)                      # every round passed and a later gate failed the build
        self.assertEqual((failed['ready'], failed['passed_first_check'], failed['cost_per_completed_usd']), (0, 0, None))
        unknown = writer('ready')                          # no round record: the product is ready, its first check is not known
        self.assertEqual((unknown['ready'], unknown['passed_first_check'], unknown['first_check_unknown']), (1, 0, 1))

    def test_the_product_belongs_to_the_model_whose_code_was_checked(self):
        report = quality_report({'b': ('ready', [call('codegen', 'a', '0.50'), call('codegen', 'b', '0.10', trace='t2'), check(trace='t2')], [OK])})
        writer, = report['per_writer']
        self.assertEqual((writer['model'], writer['passed_first_check'], writer['cost_per_completed_usd']), ('b', 1, '0.600000'))

    def test_a_product_carries_its_reviews_and_its_game_playtest(self):
        report = quality_report({'b': ('ready', [call('architecture', 'x', '5'), call('codegen', 'a', '0.10'), call('review', 'r', '0.02'),
                                                 call('game_playtest', 'g', '0.40'), check()], [OK])})
        self.assertEqual(report['per_writer'][0]['cost_per_completed_usd'], '0.520000')

    def test_a_build_nobody_could_judge_does_not_make_the_others_dearer(self):
        report = quality_report({'b1': ('ready', [call('codegen', 'a', '0.10', 1000), check()], [OK]),
                                 'b2': ('failed', [call('codegen', 'a', '9', 9000), check()], None),
                                 'b3': ('failed', [call('codegen', 'a', '5', 5000)], None)})          # stopped before its first check
        row = rows_of(report, 'codegen')['a']
        self.assertEqual((row['cost_per_completed_usd'], row['seconds_per_completed'], row['known_cost_usd']), ('0.100000', 1.0, '14.100000'))
        self.assertEqual((row['judged'], row['results']['not_judged'], report['builds_not_judged']), (1, 2, 2))

    def test_an_unknown_cost_makes_the_figure_a_minimum_and_never_a_zero(self):
        report = quality_report({'b': ('ready', [call('codegen', 'a', '0.10'), call('codegen', 'a', None), check()], [OK])})
        row = rows_of(report, 'codegen')['a']
        self.assertEqual((row['cost_complete'], row['cost_per_completed_usd']), (False, '0.100000'))
        self.assertIn('cost at least $0.100000', script.render(report))
        self.assertIn('לפחות $0.1000', render_html(report))

    def test_the_providers_own_cost_wins_and_the_authorized_amount_is_never_a_cost(self):
        report = quality_report({'b': ('ready', [
            call('codegen', 'a', '0.10', provider_reported_cost_usd='0.07', authorized_cost_usd='9'),
            call('codegen', 'a', None, authorized_cost_usd='9'), check()], [OK])})
        self.assertEqual(rows_of(report, 'codegen')['a']['known_cost_usd'], '0.070000')

    def test_a_broken_check_is_left_out_of_the_pass_rate(self):
        report = quality_report({'b': ('failed', [call('codegen', 'a'), check(FAIL)], [rnd('PREVIEW_EXCEPTION')])})
        row = rows_of(report, 'codegen')['a']
        self.assertEqual((row['judged'], row['pass_rate'], row['results']['check_broke']), (0, None, 1))
        self.assertIn('passed not judged', script.render(report))

    def test_a_stage_without_a_check_is_never_called_passed(self):
        report = quality_report({'b': ('ready', [call('architecture', 'a'), call('architecture', 'a', outcome='error'), check()], [OK])})
        row = rows_of(report, 'architecture')['a']
        self.assertEqual((row['judged_by'], row['tasks'], row['completed'], row['pass_rate'], row['cost_per_completed_usd']),
                         ('answer only', 2, 1, None, '0.020000'))

    def test_an_unfinished_build_and_one_without_calls_are_counted_and_left_out(self):
        report = quality_report({'b': ('testing', [call('codegen', 'a')], None), 'c': ('failed', [], None), 'd': (None, [], None)})
        self.assertEqual((report['builds'], report['unfinished_builds'], report['builds_without_calls'], report['per_model_task']),
                         (0, 2, 1, []))

    def test_rows_from_the_database_keep_their_build(self):
        def row(build, r):
            return tuple({**r, 'build_id': build, 'attempt_seq': 0}.get(k) for k in COLUMNS)
        report = report_from_rows({'b1': ('ready', [OK]), 'b2': ('ready', [OK])},
                                  [row('b1', call('codegen', 'a')), row('b2', check())])
        self.assertEqual(rows_of(report, 'codegen')['a']['results']['not_judged'], 1)     # another build's pass judges nothing

    def test_the_page_escapes_a_model_name_and_is_empty_without_a_report(self):
        page = render_html(quality_report({'b': ('ready', [call('codegen', '<b>x</b>'), check()], [OK])}))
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

    GOOD = {'build': {'id': 'bld_1', 'status': 'ready'}, 'model_attempts': [call('codegen', 'a', '0.10'), check()],
            'repair': {'snapshots': [OK]}}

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
