"""Run unittest modules one after the other, time each, and name the slow one when the deadline passes (warehouse 166).

AcceptanceW (tests/test_m4_acceptance.py) re-runs every test module in one subprocess and used to give it one number:
600 s, and on a timeout `subprocess.run` raised with no word about WHICH module was running. The 2026-11-22 ceiling
raise (300 -> 600) and the reports of 2026-11-29 ("exceeds 600 s under load") could not say where the time went.

  python scripts/timed_unittest.py --deadline 540 tests.test_a tests.test_b ...

Every module's seconds are printed as `MODULE_SECONDS <name> <seconds>` on stderr as it finishes. When --deadline
elapses the module that is running is named (`DEADLINE_EXCEEDED while running <name>`), with the slowest finished
modules, and the exit code is 124. A deadline is never silently extended; a module that does not finish fails loudly.
Otherwise the output ends like unittest's: `Ran N tests`, then `OK` or `FAILED (...)`, and the exit code is 0 or 1."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
import unittest

EXIT_DEADLINE = 124


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--deadline', type=int, required=True, help='whole seconds for all modules together')
    ap.add_argument('modules', nargs='+')
    args = ap.parse_args(argv)
    sys.path.insert(0, os.getcwd())     # `python -m unittest` puts the working directory on the path; a script path does not
    if args.deadline < 1:
        ap.error('--deadline must be at least 1 second')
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
