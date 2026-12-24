"""Independent tasks of one layer of the approved plan run at the same time (OMNI_PLAN_DRIVEN=owner).

VerificationGroup runs the post-build checks one after another. When the plan drives the build, the recorder gives the group
this runner: checks whose plan tasks are in the same layer (ExecutionGraph.layers) run together, at most `width` at a time.
What the group does with the reports is unchanged: it gets one per check, in the order of the checks, so the verdict, the
failures and their order are those of the sequential run.

  width     what the sandbox DECLARES it can run at once (`parallel_runs`), never above MAX_WIDTH. A sandbox that declares
            nothing runs one at a time: the production runner answers one request at a time and the client's time limit
            includes the wait, so sending more would end checks that did nothing wrong.
  money     the build has one budget and the gateway authorizes against it without a lock. PaidTurn: of the checks that run
            together, one at a time may call a model, from before the call is authorized until that check ends.
  a stop    (cancel, deadline, budget, a lost ledger) starts no other check, waits for those that already run and ends the
            build with the same exception.

A check that is told whether the others failed (the review, `group_context`) and one the plan has no task for run alone.
"""
from __future__ import annotations

import contextvars
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..verification_group import layer_id

MAX_WIDTH = 3
STAGE_OF = {'PREVIEW': 'preview', 'BEHAVIOR': 'behavior', 'BROWSER': 'browser', 'VISUAL': 'visual', 'REVIEW': 'review'}


class PaidTurn:
    """One check at a time spends. Outside a check of a parallel batch it does nothing."""

    def __init__(self):
        self._lock, self._mine = threading.Lock(), threading.local()

    def take(self) -> None:
        if getattr(self._mine, 'held', None) is False:
            self._lock.acquire()
            self._mine.held = True

    def run(self, fn):
        self._mine.held = False
        try:
            return fn()
        finally:
            if self._mine.held:
                self._lock.release()
            self._mine.held = None


class PlanLayers:
    """The group's `stage_runner`. `last` says how the checks of the last run were run."""

    def __init__(self, graph, sandbox):
        self._layer_of = {graph.by_id[t].stage: (n, t) for n, layer in enumerate(graph.layers()) for t in layer}
        self._sandbox = sandbox
        self.turn = PaidTurn()
        self.last: dict | None = None

    def width(self) -> tuple[int, str]:
        declared = getattr(self._sandbox, 'parallel_runs', None)
        if type(declared) is not int or declared < 1:
            return 1, 'the sandbox does not say that it can run more than one check at a time'
        return min(declared, MAX_WIDTH), f'the sandbox can run {declared} at a time, the plan at most {MAX_WIDTH}'

    def batches(self, stages) -> list[list[int]]:
        """Neighbouring checks of the same layer of the plan, by their place in `stages`."""
        out, previous = [], None
        for i, stage in enumerate(stages):
            layer, _ = self._layer_of.get(STAGE_OF.get(layer_id(stage)), (None, None))
            alone = layer is None or getattr(type(stage), 'group_context', False)
            if not alone and layer == previous:
                out[-1].append(i)
            else:
                out.append([i])
            previous = None if alone else layer
        return out

    def __call__(self, stages, run) -> list:
        """One report per stage, in order. `run(stage, others_failed)` is the group's own way to run one."""
        width, why = self.width()
        began, reports, rows = time.monotonic(), [None] * len(stages), []
        self.last = {'width': width, 'because': why, 'checks': rows}

        def one(i: int, batch: int, others_failed: bool):
            name = layer_id(stages[i])
            row = {'task': self._layer_of.get(STAGE_OF.get(name), (None, None))[1], 'check': name, 'batch': batch,
                   'started_ms': int((time.monotonic() - began) * 1000)}
            rows.append(row)
            try:
                reports[i] = run(stages[i], others_failed)
            finally:
                row['ended_ms'] = int((time.monotonic() - began) * 1000)

        for n, batch in enumerate(self.batches(stages)):
            failed = any(r is not None and not r.passed for r in reports)
            if width == 1 or len(batch) == 1:
                for i in batch:
                    one(i, n, failed or any(r is not None and not r.passed for r in reports))
                continue
            stop = threading.Event()

            def checked(i, n=n, failed=failed, stop=stop):
                if stop.is_set():
                    return
                try:
                    self.turn.run(lambda: one(i, n, failed))
                except BaseException:
                    stop.set()
                    raise
            with ThreadPoolExecutor(max_workers=width, thread_name_prefix='plan-layer') as pool:
                try:
                    running = [pool.submit(contextvars.copy_context().run, checked, i) for i in batch]
                    errors = [f.exception() for f in running]
                except BaseException:            # the queue's own time limit reaches the worker's thread, not the checks'
                    stop.set()
                    raise
            for error in errors:
                if error is not None:
                    raise error
        return reports


def at_once(checks: list[dict]) -> int:
    """The most checks that were running at the same moment, from their times."""
    return max((sum(1 for b in checks if b['started_ms'] <= a['started_ms'] < b.get('ended_ms', a['started_ms'] + 1))
                for a in checks), default=0)
