"""Run unittest modules one after the other, time each, and name the slow one when the deadline passes (warehouse 166).

AcceptanceW (tests/test_m4_acceptance.py) re-runs every test module in one subprocess and used to give it one number:
600 s, and on a timeout `subprocess.run` raised with no word about WHICH module was running. The 2026-11-22 ceiling
raise (300 -> 600) and the reports of 2026-11-29 ("exceeds 600 s under load") could not say where the time went.

  python scripts/timed_unittest.py --deadline 540 [--workers 4] tests.test_a tests.test_b ...

Every module's seconds are printed as `MODULE_SECONDS <name> <seconds>` on stderr as it finishes. When --deadline
elapses the module that is running is named (`DEADLINE_EXCEEDED while running <name>`), with the slowest finished
modules, and the exit code is 124. A deadline is never silently extended; a module that does not finish fails loudly.
With --workers N (N > 1) the modules are taken from one shared queue by N forked worker processes, so one slow module no
longer holds up the rest (2026-11-29: W's single-process run passed 570 s on CI at 532 of 601 modules). Each module still runs
whole in one process, keeps its own pass/fail and seconds, a worker that dies fails the run naming its module, and the
deadline names every module that is running. --workers 1 (the default) is the one-process run, unchanged.
With --costs PATH (the committed table scripts/ci_shard_costs.json: measured seconds per test file) the modules are started
longest first, a module the table does not list FIRST (a new module is unknown, so it is not left for the end), ties by name:
the queue order of the workers decides when a slow module starts, and a 53 s module that starts at second 520 of 570 is the one
the deadline names (tests.test_led_conversation, the last module of three failed shards, 2026-12-21). The order is printed as
`MODULE_ORDER <n> modules; unknown first: k; first: a, b, c`. A table that cannot be read raises; the deadline is not moved.
A module in which unittest finds no test (pytest-style functions only) runs nothing here: it is named, `MODULE_NO_TESTS <name>`.
Otherwise the output ends like unittest's: `Ran N tests`, then `OK` or `FAILED (...)`, and the exit code is 0 or 1."""
from __future__ import annotations

import argparse
import io
import multiprocessing
import os
import queue
import signal
import sys
import time
import unittest

EXIT_DEADLINE = 124


def order_longest_first(modules, costs):
    """Modules sorted for the queue: unknown ones first (by name), then by measured seconds, longest first, ties by name.
    `tests.test_x` is the table key `tests/test_x.py`."""
    key = lambda name: '/'.join(name.split('.')) + '.py'
    unknown = sorted(m for m in modules if key(m) not in costs)
    known = sorted((m for m in modules if key(m) in costs), key=lambda m: (-costs[key(m)], m))
    return unknown + known, len(unknown)


def _worker(index, todo, events, current):
    """One worker process: take a module name, run it whole, report; None on the queue means no more modules."""
    while True:
        name = todo.get()
        if name is None:
            events.put(('done', index))
            return
        current.value = name.encode()[:250]      # shared memory, written before the module runs: it survives a hard kill
        began = time.perf_counter()
        try:
            stream = io.StringIO()
            if not unittest.defaultTestLoader.loadTestsFromName(name).countTestCases():
                events.put(('empty', index, name))
            res = unittest.TextTestRunner(stream=stream, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromName(name))
            ok = res.wasSuccessful()
            current.value = b''
            events.put(('result', index, name, time.perf_counter() - began, res.testsRun, len(res.failures),
                        len(res.errors), '' if ok else stream.getvalue()))
        except BaseException as exc:   # a module that cannot even be run is a failure, never a silent skip
            events.put(('result', index, name, time.perf_counter() - began, 0, 0, 1, f'{name}: worker raised {exc!r}\n'))


def run_parallel(args) -> int:
    ctx = multiprocessing.get_context('fork')
    todo, events = ctx.Queue(), ctx.Queue()
    for name in args.modules:
        todo.put(name)
    count = min(args.workers, len(args.modules))
    for _ in range(count):
        todo.put(None)
    current = [ctx.Array('c', 256) for _ in range(count)]
    procs = [ctx.Process(target=_worker, args=(i, todo, events, current[i]), daemon=True) for i in range(count)]
    started = time.perf_counter()
    for proc in procs:
        proc.start()
    seconds: dict[str, float] = {}
    finished_workers: set[int] = set()
    ran = failures = errors = 0
    reports: list[str] = []

    def running_now() -> list[str]:
        return sorted(c.value.decode() for c in current if c.value)

    def stop() -> None:
        for proc in procs:
            if proc.is_alive():
                proc.terminate()

    while len(finished_workers) < count:
        left = args.deadline - (time.perf_counter() - started)
        if left <= 0:
            slowest = sorted(seconds.items(), key=lambda kv: -kv[1])[:5]
            now = ', '.join(running_now()) or '?'
            print(f'\nDEADLINE_EXCEEDED while running {now} ({len(seconds)} of {len(args.modules)} modules finished in '
                  f'{time.perf_counter() - started:.0f} s of {args.deadline} s; {count} workers)', file=sys.stderr, flush=True)
            print('SLOWEST_FINISHED ' + ', '.join(f'{n} {s:.0f}s' for n, s in slowest), file=sys.stderr, flush=True)
            stop()
            return EXIT_DEADLINE
        try:
            event = events.get(timeout=min(left, 1.0))
        except queue.Empty:
            for i, proc in enumerate(procs):   # a worker that died without saying so (crash, kill) fails the run, naming its module
                if i not in finished_workers and not proc.is_alive() and events.empty():
                    print(f'WORKER_DIED {i} exit {proc.exitcode} while running {current[i].value.decode() or "?"}', file=sys.stderr, flush=True)
                    stop()
                    return 1
            continue
        if event[0] == 'done':
            finished_workers.add(event[1])
        elif event[0] == 'empty':
            print(f'MODULE_NO_TESTS {event[2]}', file=sys.stderr, flush=True)
        else:
            _, i, name, secs, n_run, n_fail, n_err, text = event
            seconds[name] = secs
            ran, failures, errors = ran + n_run, failures + n_fail, errors + n_err
            if text:
                reports.append(f'==== {name} ====\n{text}')
            print(f'MODULE_SECONDS {name} {secs:.1f}', file=sys.stderr, flush=True)
    for proc in procs:
        proc.join(timeout=5)
    for report in reports:
        print(report, file=sys.stderr)
    print(f'\nRan {ran} tests in {time.perf_counter() - started:.3f}s ({count} workers)\n', file=sys.stderr)
    ok = not failures and not errors and len(seconds) == len(args.modules)
    print('OK' if ok else f'FAILED (failures={failures}, errors={errors}, modules run={len(seconds)} of {len(args.modules)})',
          file=sys.stderr, flush=True)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--deadline', type=int, required=True, help='whole seconds for all modules together')
    ap.add_argument('--workers', type=int, default=1, help='worker processes sharing the module queue (default 1: one process)')
    ap.add_argument('--costs', default=None, help='the committed seconds-per-test-file table: start the longest modules first')
    ap.add_argument('modules', nargs='+')
    args = ap.parse_args(argv)
    sys.path.insert(0, os.getcwd())     # `python -m unittest` puts the working directory on the path; a script path does not
    if args.deadline < 1:
        ap.error('--deadline must be at least 1 second')
    if args.workers < 1:
        ap.error('--workers must be at least 1')
    if args.costs is not None:
        from scripts.ci_shard import load_costs     # raises on a missing or malformed table: no silent fall-back to the given order
        args.modules, unknown = order_longest_first(args.modules, load_costs(args.costs))
        print(f"MODULE_ORDER {len(args.modules)} modules; unknown first: {unknown}; first: {', '.join(args.modules[:5])}",
              file=sys.stderr, flush=True)
    if args.workers > 1:
        return run_parallel(args)
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=1)
    result = runner._makeResult()
    seconds: dict[str, float] = {}
    current = {'name': None, 'since': 0.0}

    def on_alarm(signum, frame):
        # Not an exception: unittest catches every exception a test raises and would record this as that test's error
        # and go on. The deadline is a fact about the whole run, so say where it was and leave at once.
        running = current['name']
        spent = time.perf_counter() - current['since']
        slowest = sorted(seconds.items(), key=lambda kv: -kv[1])[:5]
        print(f'\nDEADLINE_EXCEEDED while running {running} ({spent:.0f} s into it; {len(seconds)} of {len(args.modules)} '
              f'modules finished in {time.perf_counter() - started:.0f} s of {args.deadline} s)', file=sys.stderr, flush=True)
        print('SLOWEST_FINISHED ' + ', '.join(f'{n} {s:.0f}s' for n, s in slowest), file=sys.stderr, flush=True)
        os._exit(EXIT_DEADLINE)

    signal.signal(signal.SIGALRM, on_alarm)
    started = time.perf_counter()
    signal.alarm(args.deadline)
    for name in args.modules:
        current['name'], current['since'] = name, time.perf_counter()
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        if not suite.countTestCases():
            print(f'MODULE_NO_TESTS {name}', file=sys.stderr, flush=True)
        suite(result)
        seconds[name] = time.perf_counter() - current['since']
        print(f'MODULE_SECONDS {name} {seconds[name]:.1f}', file=sys.stderr, flush=True)
    signal.alarm(0)
    result.printErrors()
    total = time.perf_counter() - started
    print(f'\nRan {result.testsRun} tests in {total:.3f}s\n', file=sys.stderr)
    ok = result.wasSuccessful()
    print('OK' if ok else f'FAILED (failures={len(result.failures)}, errors={len(result.errors)})', file=sys.stderr, flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
