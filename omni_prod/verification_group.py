"""The four post-build checks report TOGETHER (founder decision 2026-10-19).

Before: preview -> behaviour -> browser -> visual were nested wrappers and each returned as soon as anything inside it
had failed, so a later check ran only in a round where every earlier one passed. Rehearsal 39295707756: behaviour
passed only after repair 3, the browser then ran for the first time, found a dead form, and no repair round was left.

Now the threshold (consistency gate, dependency gate, sandbox build + verify) still short-circuits: if it fails,
nothing below runs. When it passes, EVERY stage's check runs against it (preview, behaviour, browser, visual) and
the round produces ONE ExecutionReport: the most severe failing stage (by `AutonomousProductEngine.progress()`) in
full, plus one `ALSO_FAILING` line naming every other failing check, so nothing is swallowed and the repairer is not
handed four unrelated failure dumps. progress() skips that line. The repair loop ranks the round by EVERY failure, which
`group_failures` keeps in full (AutonomousProductEngine.rank/judge; bld_cb2d1b90a90f430c98603d14f8afa1a8, 2026-11-24:
ranked by its head stage alone, a version that fixed the review and still failed VISUAL was discarded six times).

The stages stay nested over the threshold (stage[i]._inner is stage[i-1]) so `find_in_chain`, attribute delegation
and `_run` resolve as before; only the order of execution changes.
"""
from __future__ import annotations
import logging
import re
import time

from .autonomous_core import SUMMARY_FAILURE_ID, AcceptanceFailure, ExecutionReport

log = logging.getLogger(__name__)


def _stage_rank(report) -> int:
    from .autonomous_core import AutonomousProductEngine
    return AutonomousProductEngine.progress(report)[0]

# A file:line pointer names a FILE: its extension starts with a letter. bld_cb2d1b90 (2026-11-24): the old pattern
# ([\w./-]+\.\w+:\d+) read the contrast ratios '3.5:1' and '4.5:1' in a review finding as pointers, and the review
# became the round's head stage on that alone.
_POINTER = re.compile(r'[\w./-]+\.[A-Za-z]\w*:\d+')

def _has_pointer(report) -> bool:
    return any(_POINTER.search(f.message or '') for f in report.failures)

def _rank_key(t):
    rank = t[0]
    return (rank > 3, (not _has_pointer(t[2])) if rank > 3 else False, rank, t[1])


def _summary_line(report) -> str:
    f = next((x for x in report.failures if _POINTER.search(x.message or '')), report.failures[0])
    more = f' (+{len(report.failures) - 1} more)' if len(report.failures) > 1 else ''
    msg = ' '.join(f.message.split())
    m = _POINTER.search(msg)
    if m is None:
        body = msg[:220]
    else:
        head = msg[:m.start()]
        body = (head if len(head) <= 220 else head[:220]) + m.group(0)
    return f'{f.acceptance_id}: {body}{more}'


_LAYER_IDS = {'PreviewReadyExecutor': 'PREVIEW', 'BehaviorAcceptanceExecutor': 'BEHAVIOR', 'BrowserFlowExecutor': 'BROWSER',
              'VisualQAExecutor': 'VISUAL', 'ProductReviewExecutor': 'REVIEW',
              'GameProbeExecutor': 'BEHAVIOR'}      # a game's play is its behaviour stage (review of #646, N2)


def layer_id(stage) -> str:
    name = type(stage).__name__
    return _LAYER_IDS.get(name, name.replace('Executor', '').upper() or 'STAGE')


def _run_stage(stage, *, repository, spec, base, others_failed):
    """One stage's check that can neither stop the group nor pass by accident (red team, 2026-10-19):
    an exception becomes that stage's failure ('<LAYER>_EXCEPTION'), and passed=False without any failure record
    gets one ('<LAYER>_unspecified')."""
    lid = layer_id(stage)
    try:
        if getattr(type(stage), 'group_context', False):   # the review: told whether the others failed this round
            r = stage.check(repository=repository, spec=spec, report=base, others_failed=others_failed)
        else:
            r = stage.check(repository=repository, spec=spec, report=base)
    except Exception as exc:                                # e.g. TimeoutError in preview must not skip the rest
        from .verification_verdict import reraise_control
        reraise_control(exc)                                # T4: cancel / ledger / budget stop the whole build
        return ExecutionReport(False, (AcceptanceFailure(
            f'{lid}_EXCEPTION', f'{lid.lower()} check raised {type(exc).__name__}: {str(exc)[:300]}',
            'The check itself crashed before it could judge the product; the other checks still ran.'),), base.build_log)
    if r is None or not isinstance(getattr(r, 'passed', None), bool):
        return ExecutionReport(False, (AcceptanceFailure(f'{lid}_unspecified', f'{lid.lower()} check returned no report'),),
                               base.build_log)
    if r.passed and r.failures:                             # T4: "passed" with failures is contradictory -> FAIL
        return ExecutionReport(False, tuple(r.failures) + (AcceptanceFailure(
            f'{lid}_contradictory', f'{lid.lower()} check reported passed together with {len(r.failures)} failure(s)'),),
            r.build_log)
    if not r.passed and not r.failures:                     # a failure with no record is still a failure
        return ExecutionReport(False, (AcceptanceFailure(f'{lid}_unspecified',
                                                         f'{lid.lower()} check failed without saying why'),), r.build_log)
    return r


def _only_busy(report) -> bool:
    from .remote_sandbox import BUSY_WORDS
    return not report.passed and bool(report.failures) and all(
        BUSY_WORDS in part for f in report.failures for part in (f.message or '').split('; '))      # each viewport of the visual check is a part


RUNS_AGAIN = 2              # a check that found the sandbox runner busy to the end of its call runs this many times more
ROOM_AFTER_SECONDS = 90     # what is left for the end of the build after the last of them (visual_qa.MOTION_MARGIN_S)
NEVER_RAN = 'the sandbox runner had no place for it in the time this build had; the check never ran to its end, so it did not judge the product'


def never_ran(report) -> bool:
    """No check of this round refused the product: every one that did not pass is one that never ran. The group writes this
    sentence only when that is so (and OMNI_CHECK_NOT_RUN_ENDS is on); a failure that a gate outside the group adds is a real one. The whole sentence is compared: words of a product inside a failure are never read as this one."""
    failures = [f for f in getattr(report, 'failures', None) or () if f.acceptance_id != SUMMARY_FAILURE_ID]
    return bool(failures) and not report.passed and report.failures[0] is failures[0] and all(
        f.acceptance_id.endswith('_UNVERIFIED') and f.message ==
        f"{f.acceptance_id.removesuffix('_UNVERIFIED').lower()} check could not verify the product: {NEVER_RAN}" for f in failures)


class VerificationGroup:
    seconds_to_run_again = None     # build_control.install: hears a stop, then the seconds the build still has. None: nothing runs again
    def __init__(self, threshold, stages):
        if not stages:
            raise ValueError('VerificationGroup needs at least one stage')
        from .feature_flags import check_not_run_ends
        self._threshold = threshold
        self._stages = tuple(stages)
        self._inner = self._stages[-1]          # chain walkers (find_in_chain) and attribute lookups go through here
        self._ends_not_run = check_not_run_ends()       # read here, before anything is paid for: a mistyped value raises
        self.group_failures = ()                # every failure of the last round, in full (failure taxonomy)

    def __getattr__(self, item):
        if item.startswith('__') or item in ('_inner', '_threshold', '_stages', 'group_failures'):
            raise AttributeError(item)
        return getattr(self._inner, item)

    def _once(self, check, until=float('inf')):
        """One run of a check -> (report, kept from running by a busy runner?, had a command of it started?)."""
        from .remote_sandbox import SandboxBusy, this_check
        mine = this_check()
        gave_up, cut, mine.until, mine.answered = mine.gave_up, mine.cut, until, set()
        try:
            r = check()
        except SandboxBusy as exc:                                       # the threshold's own; a stage's is in its report
            return exc, True, mine.cut > cut
        finally:
            mine.until = float('inf')
        return r, mine.gave_up > gave_up and _only_busy(r), mine.cut > cut

    def _again(self, name, check, r, started):
        """A check that only said that the sandbox runner was busy runs again, at most RUNS_AGAIN times, with no model asked: such a
        check ends before its critic. Only with room for a whole call before the build's own end, and no call of it may pass that end."""
        client = getattr(getattr(self._threshold, '_run', None), '__self__', None)
        room = getattr(getattr(client, 'config', None), 'timeout_seconds', 240.0) + ROOM_AFTER_SECONDS
        time_left = self.seconds_to_run_again if callable(self.seconds_to_run_again) else lambda: 0.0
        for again in range(RUNS_AGAIN):
            left = time_left()
            if left < room:
                break
            log.warning('the sandbox runner was busy: %s runs again (%d of %d)', name, again + 1, RUNS_AGAIN)
            r, busy, cut = self._once(check, time.monotonic() + left - ROOM_AFTER_SECONDS)
            started = started or cut
            if not busy:
                return r, False, started
        log.warning('the sandbox runner was busy each time: %s did not run', name)
        return r, True, started

    def execute(self, *, repository, spec):
        self.group_failures = ()
        threshold = lambda: self._threshold.execute(repository=repository, spec=spec)
        base, busy, started = self._once(threshold)
        if busy:
            base, busy, _ = self._again('the build check', threshold, base, started)
            if busy:
                raise base                      # as before: the build ends, nothing is repaired
        if not base.passed:
            return base                         # a threshold failure: the post-build checks do not run
        ran_again = False
        results = {}                            # order -> (report, busy, started)

        def check(order):
            stage, others = self._stages[order], any(not r.passed for i, (r, *_) in results.items() if i != order)
            return lambda: _run_stage(stage, repository=repository, spec=spec, base=base, others_failed=others)

        def busy_ones_again():
            """After the others, and only while none of them refused the product: a real failure needs the time for its repair."""
            nonlocal ran_again
            waiting, ran_again = [i for i, (_, busy, _) in results.items() if busy and not ran_again], True    # once a round
            for order in waiting:
                if any(not r.passed and not busy for r, busy, _ in results.values()):
                    return
                r, _, started = results[order]
                results[order] = self._again(layer_id(self._stages[order]), check(order), r, started)
        for order, stage in enumerate(self._stages):          # every stage runs; none returns early
            if getattr(type(stage), 'group_context', False):
                busy_ones_again()                               # before the review: it is told whether the others failed
            results[order] = self._once(check(order))
        busy_ones_again()
        failed = [(_stage_rank(r), order, r) for order, (r, *_) in results.items() if not r.passed]   # _run_stage guarantees a failure record
        if not failed:
            return base
        never = {order for order, (r, busy, started) in results.items() if busy and not started} if self._ends_not_run else set()
        if never.issuperset(order for _, order, _ in failed):       # nothing that ran refused the product
            from .verification_verdict import unverified
            failed = [(_stage_rank(u), order, u) for _, order, r in failed
                      for u in [unverified(layer_id(self._stages[order]), NEVER_RAN, r.build_log)]]
        failed.sort(key=lambda t: (t[1] in never, *_rank_key(t)))    # 0-3 always first; within 4-9 the pointer wins, the rank only breaks ties
        self.group_failures = tuple(f for _, _, r in failed for f in r.failures)
        worst = failed[0][2]
        failures = list(worst.failures)                         # the most severe stage in full
        if len(failed) > 1:                                     # + ONE line about everything else that failed
            failures.append(AcceptanceFailure(
                SUMMARY_FAILURE_ID,
                SUMMARY_PREFIX + ' | '.join(_summary_line(r) for _, _, r in failed[1:]),
                'Fix the failure above first; these other checks also failed on the same version.'))
        # The threshold passed, so its test count is this version's (the release policy's tests row reads it; without
        # it a version whose sandbox tests passed showed UNKNOWN, or FAIL when ALSO_FAILING was read as a test).
        return ExecutionReport(False, tuple(failures), worst.build_log, tests_executed=base.tests_executed)


SUMMARY_PREFIX = 'also failing in this round: '
_SUMMARISED = re.compile(r'([A-Za-z][\w-]*): ')


def summarised_ids(message: str) -> list[str]:
    """The check ids an ALSO_FAILING line names ('<id>: <first failure>[ (+N more)]' joined by ' | '), in order. A
    segment that does not start with an id (a ' | ' inside a quoted message) belongs to the one before it."""
    text = str(message or '')
    if text.startswith(SUMMARY_PREFIX):
        text = text[len(SUMMARY_PREFIX):]
    out = []
    for segment in text.split(' | '):
        m = _SUMMARISED.match(segment)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def kept_failures(result) -> list:
    """Every failure of the version a build ended on, lowest stage first (the order in which they block). From the
    engine's full list (AutonomousResult.full_failures); a result without one gives its report's failures, the
    ALSO_FAILING line kept -- never cut -- and placed by the lowest stage it names."""
    from .autonomous_core import AutonomousProductEngine as E
    report = getattr(result, 'report', None)
    if report is None or getattr(report, 'passed', False):
        return []
    failures = list(getattr(result, 'full_failures', ()) or ()) or list(getattr(report, 'failures', ()) or ())

    def stage(f):
        if f.acceptance_id == SUMMARY_FAILURE_ID:
            named = [E.stage_rank(AcceptanceFailure(i, '')) for i in summarised_ids(f.message)]
            return min(named, default=11)
        return E.stage_rank(f)
    return [f for _, _, f in sorted((stage(f), i, f) for i, f in enumerate(failures))]


def failure_list(failures, budget: int, item_chars: int = 240) -> str:
    """'<id>: <message>' for each failure, '; '-joined, within `budget` characters. When they do not all fit, the
    ones left out are counted in a closing '(+N more: <id> <count>, ...)' that is never cut (bld_cb2d1b90: the
    message kept four items and dropped the fifth, the one that carried VISUAL)."""
    items = [f'{f.acceptance_id}: {f.message}'[:item_chars] for f in failures]
    text = '; '.join(items)
    if len(text) <= budget:
        return text
    for keep in range(len(items) - 1, -1, -1):
        counts: dict[str, int] = {}
        for f in failures[keep:]:
            counts[f.acceptance_id] = counts.get(f.acceptance_id, 0) + 1
        tail = f'(+{len(items) - keep} more: ' + ', '.join(f'{k} {n}' for k, n in counts.items()) + ')'
        text = '; '.join(items[:keep] + [tail])
        if len(text) <= budget:
            return text
    return tail[:budget]
