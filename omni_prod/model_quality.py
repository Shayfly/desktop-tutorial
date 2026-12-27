"""How good, how slow and how expensive each model is per type of task, counted per COMPLETED task and not per call (track E04).

Pure: rows in, numbers out. No clock, no database, no price table. It reads two records a build already stores: its calls
(`task_attempts`, attempt_ledger) and its rounds (`evidence_json.round_snapshots`, worker_tasks.install_round_snapshots). The readers are
the owner's cost page (owner_costs.cost_report) and the offline script (scripts/model_quality_report.py over evidence_export files).

Why both: the verification row of the ledger is written INSIDE the skill, picture, window and site gates, so it says PASS for a round
that one of them refused. The round record holds the engine's own decision, after every gate, and the ids of what failed.

What is counted:
  * Stages are owner_costs.stage_of, the one mapping.
  * CHECKED_STAGES (code, repair, change): ONE TASK is all the calls of one stage between two verification runs of one worker run, so
    a fallback, a retry, a continuation or the steps of one agentic repair never look like several tasks. It belongs to the model
    that gave its last answer, and it carries the cost and the time of every call in it, another model's failed try included.
    It ends as exactly one of RESULTS, by the round that judged it.
  * A build whose verification runs and rounds do not match one to one (a crash, a stop, checks after the last round) judges none of
    its tasks: they are NOT_JUDGED, never guessed.
  * Every other stage has no check of its own. Its unit is one call, "completed" means only that the model answered, and the
    row says so (`judged_by`): it is not a quality score.
  * Cost per completed task = the known cost of the row's tasks whose result is known, failed ones included, over the completed ones.
    None when nothing was completed. `cost_complete` is False when a call's cost is unknown: the figure is then a minimum.
  * per_writer follows a product to the end: the model whose code was checked, whether the BUILD ended ready, and what the code, the
    repairs and the reviews together cost per product that did.
What is not known is counted by its name and never folded into a pass or a failure. Limits: docs/ops/model-quality-report.md.
"""
from __future__ import annotations

import html
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Iterable

from .owner_costs import _TERMINAL_STATUSES, stage_of

CHECKED_STAGES = ('codegen', 'repair', 'modification')
PRODUCT_STAGES = CHECKED_STAGES + ('review', 'vision_checks', 'other')      # what a written product costs; `other` holds a game's picture review
PASSED, FAILED, RETURNED = 'passed', 'failed_check', 'returned_by_review'
CHECK_BROKE, NOT_JUDGED, NO_ANSWER = 'check_broke', 'not_judged', 'no_answer'
RESULTS = (PASSED, FAILED, RETURNED, CHECK_BROKE, NOT_JUDGED, NO_ANSWER)
REVIEW_IDS = frozenset({'REVIEW', 'DESIGN'})               # product_review.REVIEW_FAILURE_ID, design_review.DESIGN_FAILURE_ID
SUMMARY_ID = 'ALSO_FAILING'                                # autonomous_core.SUMMARY_FAILURE_ID: a count, not a check
NOT_RUN = ('_UNVERIFIED', '_EXCEPTION')                    # verification_verdict: the check itself could not run
CONTINUATION_MARK = 'continuation #'       # routed_gateway._ContinuationLedger: its time is already inside its parent call's

# A recovered build has one trace_id per worker, each with its own attempt_seq from 0: the runs stay apart, in the order they started.
# The failure text is never read: it can quote the customer's product.
COLUMNS = ('build_id', 'trace_id', 'attempt_seq', 'kind', 'task_type', 'model', 'selection_reason', 'outcome', 'latency_ms',
           'metered_cost_usd', 'provider_reported_cost_usd', 'authorized_cost_usd', 'verification_class')
ATTEMPTS_SQL = (
    "SELECT build_id, trace_id, attempt_seq, kind, task_type, COALESCE(model, provider), selection_reason, outcome, latency_ms, "
    "metered_cost_usd, provider_reported_cost_usd, authorized_cost_usd, verification_class FROM task_attempts WHERE build_id = ANY(%s) "
    "ORDER BY build_id, min(created_at) OVER (PARTITION BY build_id, trace_id), trace_id, attempt_seq")


def _dec(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = Decimal(str(value))
    except InvalidOperation:
        return None
    return out if out.is_finite() else None


def _cost(row: dict) -> Decimal | None:
    """The order of owner_costs: what the provider reported, else tokens x price. The authorized amount is never a cost."""
    reported = _dec(row.get('provider_reported_cost_usd'))
    return reported if reported is not None else _dec(row.get('metered_cost_usd'))


def _refused(row: dict) -> bool:
    return _cost(row) is None and not (_dec(row.get('authorized_cost_usd')) or 0) > 0 and row.get('outcome') == 'error'


def _continuation(row: dict) -> bool:
    return CONTINUATION_MARK in str(row.get('selection_reason') or '')


def rounds_of(evidence):
    """The stored rounds of a build's evidence; None when the evidence is not a record."""
    return evidence.get('round_snapshots') if isinstance(evidence, dict) else None


def _round_result(entry: dict) -> str:
    """What one round of the engine says about the work it checked."""
    if entry.get('decision') == 'passed':
        return PASSED
    failing = entry.get('failing_all') or entry.get('failing')
    failing = [str(x) for x in failing if x != SUMMARY_ID] if isinstance(failing, list) else []
    ran = [x for x in failing if not x.endswith(NOT_RUN)]
    if failing and not ran:
        return CHECK_BROKE
    return RETURNED if ran and set(ran) <= REVIEW_IDS else FAILED


def _verdicts(rows: list[dict], rounds) -> list[str]:
    """One result for every verification row of the build, in order. The two records must agree: as many runs as rounds, and no round
    that passed over a run that failed."""
    runs = [r.get('verification_class') for r in rows if r.get('kind') == 'verification']
    rounds = [r for r in rounds if isinstance(r, dict)] if isinstance(rounds, (list, tuple)) else []
    results = [_round_result(r) for r in rounds]
    if len(runs) != len(results) or any(a == PASSED and b != 'PASS' for a, b in zip(results, runs)):
        return [NOT_JUDGED] * len(runs)
    return results


def _unit(stage: str, calls: list[dict], result: str | None) -> dict:
    answered = [c for c in calls if c.get('outcome') == 'ok' and not _continuation(c)]
    last = (answered or calls)[-1]
    costs = [_cost(c) for c in calls]
    times = [c.get('latency_ms') for c in calls if not _continuation(c)]
    return {'stage': stage, 'model': str(last.get('model') or '?'),
            'result': NO_ANSWER if not answered else result,
            'calls': len(calls), 'cost': sum((c for c in costs if c is not None), Decimal('0')),
            'unknown_costs': sum(c is None for c in costs),
            'ms': sum(t for t in times if t is not None), 'unknown_times': sum(t is None for t in times)}


def _worker_runs(rows: list[dict]) -> list[list[dict]]:
    runs: dict = {}
    for row in rows:
        runs.setdefault(row.get('trace_id'), []).append(row)
    return list(runs.values())


def work_units(rows: Iterable[dict], rounds=()) -> list[dict]:
    """The tasks of ONE build, in order. `rows` is in the order of ATTEMPTS_SQL, `rounds` is the build's round_snapshots.

    Code a worker wrote and died before checking is stored (a checkpoint) and judged by the next worker's first verification. A repair
    in the same place is lost with its worker, so nothing judges it.

    The last repair of a build that ended by itself and was never checked changed nothing the engine could check: it failed.

    A repair asked for after a round that PASSED comes from a reviewer that runs once the checks are done (the site crew's, a game's
    picture review): what passed was returned."""
    rows = list(rows)
    results = _verdicts(rows, rounds)
    verdicts = iter(results)
    complete = bool(results) and NOT_JUDGED not in results      # the build ended by itself: a stopped one stores no rounds
    units: list[dict] = []
    unchecked_code: list[dict] = []
    just_passed: list[dict] = []
    for run in _worker_runs(rows):
        open_calls: dict[str, list] = {}

        def close(result, checked):
            fresh = [_unit(stage, calls, result) for stage, calls in open_calls.items()]
            open_calls.clear()
            units.extend(fresh)
            judged = fresh or list(unchecked_code)
            for unit in () if fresh else judged:
                unit.update(result=result, checked=checked)
            just_passed[:] = [u for u in judged if u['result'] == PASSED]
            unchecked_code.clear()
            for unit in fresh:
                unit['checked'] = checked
            if not checked:
                unchecked_code.extend(u for u in fresh if u['stage'] == 'codegen' and u['result'] != NO_ANSWER)

        for row in run:
            if row.get('kind') == 'verification':
                close(next(verdicts), True)
            elif not _refused(row):                     # nothing was asked and nothing was held for it: nothing to judge
                stage = stage_of(row.get('task_type'), row.get('selection_reason'))
                if stage == 'repair':
                    for unit in just_passed:
                        unit['result'] = RETURNED
                    just_passed.clear()
                if stage in CHECKED_STAGES:
                    open_calls.setdefault(stage, []).append(row)
                elif _continuation(row) and units and units[-1]['stage'] == stage:
                    part = _unit(stage, [row], None)    # more of the answer before it: its cost, not another task
                    for key in ('calls', 'cost', 'unknown_costs'):
                        units[-1][key] += part[key]
                else:
                    units.append(_unit(stage, [row], None))
        if open_calls:
            nothing_to_check = complete and run[-1] is rows[-1] and set(open_calls) == {'repair'}
            close(FAILED if nothing_to_check else NOT_JUDGED, False)
    return units


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal('0.000001')), 'f')


def _row(units: list[dict], completed: int, priced: list[dict] | None = None) -> dict:
    """`priced`: the tasks whose cost and time are spread over the completed ones (default: all). A task whose result is
    not known cannot be a completed one, so its cost there would only make the others look dearer."""
    priced = units if priced is None else priced
    cost, ms = sum((u['cost'] for u in priced), Decimal('0')), sum(u['ms'] for u in priced)
    return {'tasks': len(units), 'completed': completed, 'calls': sum(u['calls'] for u in units),
            'calls_per_task': round(sum(u['calls'] for u in units) / len(units), 2),
            'known_cost_usd': _money(sum((u['cost'] for u in units), Decimal('0'))),
            'cost_complete': not any(u['unknown_costs'] for u in priced),
            'cost_per_completed_usd': _money(cost / completed) if completed else None,
            'seconds': round(sum(u['ms'] for u in units) / 1000, 1), 'time_complete': not any(u['unknown_times'] for u in priced),
            'seconds_per_completed': round(ms / 1000 / completed, 1) if completed else None}


def quality_report(builds: dict[str, tuple]) -> dict:
    """{build id: (status, its rows, its round_snapshots)} -> the report. A build that has not finished is left out and counted: its
    last task has not been judged yet. A build with no recorded call is counted too."""
    by_model, writers = defaultdict(list), defaultdict(list)
    left_out = {'unfinished_builds': 0, 'builds_without_calls': 0}
    counted = unmatched = 0
    for status, rows, rounds in builds.values():
        status = str(status).lower()
        if status not in _TERMINAL_STATUSES:
            left_out['unfinished_builds'] += 1
            continue
        units = work_units(rows, rounds)
        if not units:
            left_out['builds_without_calls'] += 1
            continue
        counted += 1
        unmatched += any(u['result'] == NOT_JUDGED for u in units)
        for unit in units:
            by_model[unit['stage'], unit['model']].append(unit)
        written = [u for u in units if u['stage'] == 'codegen' and u['result'] != NO_ANSWER]
        if written:
            shipped = next((u for u in written if u.get('checked')), written[-1])      # code lost with its worker was written again
            writers[shipped['model']].append({
                'ready': status == 'ready', 'first': status == 'ready' and shipped['result'] == PASSED,
                'unknown': shipped['result'] in (NOT_JUDGED, CHECK_BROKE), 'repairs': sum(u['stage'] == 'repair' for u in units),
                'units': [u for u in units if u['stage'] in PRODUCT_STAGES]})
    rows = []
    for (stage, model), units in sorted(by_model.items()):
        checked = stage in CHECKED_STAGES
        results = {r: sum(u['result'] == r for u in units) for r in RESULTS}
        judged = results[PASSED] + results[FAILED] + results[RETURNED]
        completed = results[PASSED] if checked else len(units) - results[NO_ANSWER]
        rows.append({'stage': stage, 'model': model, 'judged_by': 'verification' if checked else 'answer only',
                     **_row(units, completed, [u for u in units if u['result'] not in (NOT_JUDGED, CHECK_BROKE)] if checked else None),
                     **({'results': results, 'judged': judged,
                         'pass_rate': round(results[PASSED] / judged, 4) if judged else None} if checked
                        else {'results': {NO_ANSWER: results[NO_ANSWER]}, 'judged': 0, 'pass_rate': None})})
    products = []
    for model, items in sorted(writers.items()):
        passed = sum(i['ready'] for i in items)
        figures = _row([u for i in items for u in i['units']], passed)
        products.append({'model': model, 'products': len(items), 'ready': passed,
                         'passed_first_check': sum(i['first'] for i in items), 'first_check_unknown': sum(i['unknown'] for i in items),
                         'repairs_per_product': round(sum(i['repairs'] for i in items) / len(items), 2),
                         **{k: figures[k] for k in ('known_cost_usd', 'cost_complete', 'cost_per_completed_usd', 'seconds',
                                                    'time_complete', 'seconds_per_completed')}})
    return {'schema': 'model-quality/1', 'builds': counted, **left_out, 'builds_not_judged': unmatched, 'per_model_task': rows, 'per_writer': products}


def report_from_rows(builds: dict[str, tuple], rows: Iterable) -> dict:
    """quality_report over ATTEMPTS_SQL tuples of the builds in `builds` ({build id: (status, round_snapshots)})."""
    by_build = defaultdict(list)
    for row in rows:
        by_build[row[0]].append(dict(zip(COLUMNS, row, strict=True)))
    return quality_report({bid: (status, by_build[bid], rounds) for bid, (status, rounds) in builds.items()})


# ---- the owner's page (owner_costs.render_html) -----------------------------------------------------------------------
_STAGE_HE = {'codegen': 'כתיבת קוד', 'repair': 'תיקון', 'modification': 'שינוי', 'review': 'ביקורת', 'vision_checks': 'בדיקת תמונות',
             'architecture': 'תכנון', 'classification': 'סיווג', 'translations_and_general': 'תרגום וכללי', 'other': 'אחר'}


def _figure(value, complete: bool, form) -> str:
    return '—' if value is None else ('' if complete else 'לפחות ') + form(value)


def _usd(value) -> str:
    return f'${Decimal(value).quantize(Decimal("0.0001"))}'


def render_html(report: dict | None) -> str:
    """The section of the owner's cost page, or nothing for a report that carries none."""
    if not report:
        return ''
    table = lambda heads, rows: ("<div class='wrap'><table><tr>" + ''.join(f'<th>{h}</th>' for h in heads) + '</tr>' + ''.join(
        '<tr>' + ''.join(f'<td>{html.escape(str(c))}</td>' for c in row) + '</tr>' for row in rows) + '</table></div>')
    figures = lambda r: (_figure(r['cost_per_completed_usd'], r['cost_complete'], _usd),
                         _figure(r['seconds_per_completed'], r['time_complete'], lambda v: f'{v:g} שניות'))
    checked = [r for r in report['per_model_task'] if r['judged_by'] == 'verification']
    other = [r for r in report['per_model_task'] if r['judged_by'] != 'verification']
    name = lambda r: _STAGE_HE.get(r['stage'], r['stage'])
    return (
        f"<h2>איכות לפי מודל וסוג משימה</h2><p>{report['builds']} בניות שהסתיימו. עלות וזמן הם למשימה שהושלמה, כולל מה שעלו הניסיונות שנכשלו. "
        f"לא נספרו: {report['unfinished_builds']} שעוד לא הסתיימו, {report['builds_without_calls']} בלי קריאות. ב-{report['builds_not_judged']} בניות יש משימות שלא נשפטו: לא נבדקו, או שרישום הסבבים חסר או לא תואם. העלות שלהן לא נכנסת לעלות למשימה שעברה.</p>"
        + table(('משימה', 'מודל', 'משימות', 'עברו בדיקה', 'נכשלו בבדיקה', 'חזרו מהמבקר', 'בלי תוצאת בדיקה', 'קריאות למשימה', 'עלות למשימה שהושלמה', 'זמן'),
                [(name(r), r['model'], r['tasks'], r['results'][PASSED], r['results'][FAILED], r['results'][RETURNED],
                  r['results'][CHECK_BROKE] + r['results'][NOT_JUDGED] + r['results'][NO_ANSWER], r['calls_per_task'], *figures(r)) for r in checked])
        + '<h3>מי כתב את הקוד, ומה עלה מוצר מוכן</h3>'
        + table(('מודל', 'מוצרים', 'הסתיימו מוכנים', 'מוכנים כבר בבדיקה הראשונה', 'בדיקה ראשונה לא ידועה', 'תיקונים למוצר', 'עלות למוצר מוכן', 'זמן מודלים'),
                [(r['model'], r['products'], r['ready'], r['passed_first_check'], r['first_check_unknown'], r['repairs_per_product'], *figures(r)) for r in report['per_writer']])
        + '<h3>משימות בלי בדיקה משלהן (נספר רק אם המודל ענה)</h3>'
        + table(('משימה', 'מודל', 'קריאות', 'ענה', 'עלות לתשובה', 'זמן'),
                [(name(r), r['model'], r['tasks'], r['completed'], *figures(r)) for r in other]))
