"""intake-maintain exits promptly and cleanly on SIGTERM (2026-10-19).

Before: `python -m omni_prod.intake.reservation_worker maintain --loop 10` ran `while True: ...; time.sleep()` with no
handler. As PID 1 in its container the default SIGTERM action does not apply, so `docker compose stop -t 1500` waited the
full deadline and SIGKILLed it (exit 137) -- deploy-worker run 39218374150. The handler makes the exit graceful even
without `init: true`: the loop finishes its current pass and returns 0. Exit code 0 (not -15) proves the handler ran.
No DB, no Redis, no network: the pool and the reservation service are fakes."""
import os
import signal
import selectors
import subprocess
import sys
import textwrap
import time
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.fake_modules import fake_modules

ROOT = Path(__file__).resolve().parents[1]
# Scheduling allowance for loaded CI hosts; still far below the 600 s loop.
EXIT_WITHIN_SECONDS = 30
READ_WITHIN_SECONDS = 30

CHILD = textwrap.dedent('''
    import os, sys, signal, types
    # Observe the real handler, without replacing its behavior. The parent waits
    # for delivery before releasing the mid-pass barrier: no timed sleeps/races.
    # The marker is written with os.write on the raw descriptor, never with print(): a Python signal handler can run in
    # the middle of the main thread's own print() on the same buffered stdout, and a second print() there raises
    # "RuntimeError: reentrant call inside <_io.BufferedWriter name='<stdout>'>" -- which was the CI failure of #615
    # (tests-shard (3), job 141660011910: stderr "intake maintain failed: RuntimeError: reentrant call ..."). The code
    # under test (reservation_worker._on_term) only sets an Event and never writes from signal context.
    register_signal = signal.signal
    def observe_signal(signum, handler):
        def observed(sig, frame):
            handler(sig, frame)
            os.write(1, b'signal handled\\n')
        return register_signal(signum, observed)
    signal.signal = observe_signal
    db = types.ModuleType('omni_prod.db')
    class DatabasePool:
        def __init__(self, url): pass
        def close(self): print('pool closed', flush=True)
    db.DatabasePool = DatabasePool
    sys.modules['omni_prod.db'] = db
    from omni_prod.intake import budget, reservation_worker
    HOLD_PASS = sys.argv[1] == 'hold'
    class Svc:
        def __init__(self, pool): pass
        def relay_once(self, enqueue):
            print('pass start', flush=True)
            if HOLD_PASS:
                assert sys.stdin.readline().strip() == 'release'
            return 0
        def reconcile(self):
            print('pass done', flush=True); return 0
    budget.ReservationService = Svc
    raise SystemExit(reservation_worker.relay_main(['maintain', '--loop', '600']))
''')


class SigtermTests(unittest.TestCase):
    def _start(self, phase):
        env = {**os.environ, 'OMNI_DATABASE_URL': 'postgresql://fake/db', 'OMNI_REDIS_URL': 'redis://fake:6379/0',
               'PYTHONPATH': str(ROOT)}
        p = subprocess.Popen([sys.executable, '-c', CHILD, phase], cwd=ROOT, env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        def cleanup():
            if p.poll() is None:
                p.kill()
            p.communicate()
        self.addCleanup(cleanup)
        return p

    def _line(self, p):
        # Unbuffered binary reads keep readiness checks honest, with a deadline
        # even if startup/phase signalling regresses. No unbounded readline.
        deadline, line = time.monotonic() + READ_WITHIN_SECONDS, bytearray()
        with selectors.DefaultSelector() as ready:
            ready.register(p.stdout, selectors.EVENT_READ)
            while not line.endswith(b'\n'):
                remaining = deadline - time.monotonic()
                self.assertTrue(remaining > 0 and ready.select(remaining), 'child phase marker timed out')
                chunk = os.read(p.stdout.fileno(), 1)
                self.assertTrue(chunk, 'child exited before its phase marker')
                line.extend(chunk)
        return line.decode().strip()

    def _stop(self, p, *, release_pass=False):
        t0 = time.monotonic()
        p.send_signal(signal.SIGTERM)
        # Read until the observer's own "signal handled" (bounded, within the deadline of _line). Any other line the child
        # printed on the way is kept in order and still checked below; when the marker never comes, the failure shows
        # everything the child said on stdout and stderr, not only the first line (CI of #615: tests-shard (3), a line
        # "intake maintain: stop signal received, exiting" arrived where "signal handled" was expected, twice).
        before = []
        for _ in range(20):
            try:
                line = self._line(p)
            except AssertionError as exc:
                rest_out, rest_err = p.communicate(timeout=EXIT_WITHIN_SECONDS + 5)
                self.fail(f'{exc}; stdout before: {before!r}, then {rest_out.decode()!r}; stderr: {rest_err.decode()!r}')
            if line == 'signal handled':
                break
            before.append(line)
        else:
            self.fail(f'no "signal handled" within 20 lines: {before!r}')
        if release_pass:
            p.stdin.write(b'release\n')
            p.stdin.flush()
        out, err = p.communicate(timeout=EXIT_WITHIN_SECONDS + 5)
        out = ''.join(f'{x}\n' for x in before) + out.decode()
        if before:                                    # the order the child printed in is part of what is asserted
            self.assertEqual(before, [x for x in before if x.startswith('intake maintain:') or x == 'pass done'],
                             f'unexpected lines before "signal handled": {before!r}; stderr: {err.decode()!r}')
        return time.monotonic() - t0, out, err.decode()

    def test_sigterm_during_the_sleep_exits_0_within_seconds(self):
        p = self._start('sleep')
        self.assertEqual(self._line(p), 'pass start')
        self.assertEqual(self._line(p), 'pass done')        # first pass finished
        self.assertTrue(self._line(p).startswith('intake maintain:'))   # now in the 600 s wait
        elapsed, out, err = self._stop(p)
        self.assertEqual(p.returncode, 0, err)
        self.assertLess(elapsed, EXIT_WITHIN_SECONDS)
        self.assertIn('stop signal received, exiting', out)
        self.assertIn('pool closed', out)

    def test_sigterm_mid_pass_lets_the_pass_finish_then_exits_0(self):
        p = self._start('hold')
        self.assertEqual(self._line(p), 'pass start')       # inside relay_once
        elapsed, out, err = self._stop(p, release_pass=True)
        self.assertEqual(p.returncode, 0, err)
        self.assertLess(elapsed, EXIT_WITHIN_SECONDS)
        self.assertEqual(out.splitlines()[0], 'pass done')                 # never cut in the middle
        self.assertIn('intake maintain:', out)


class StopFlagTests(unittest.TestCase):
    """2026-12-04: the loop's stop flag was a threading.Event, whose set() and wait() share one non-reentrant lock. A signal
    handler runs between two bytecodes of the main thread, and one such point is inside Event.wait just after it took that
    lock: the handler's set() then waited for a lock its own thread held, forever (faulthandler dump of the hung child:
    threading.py:623 set <- _on_term <- threading.py:300 __enter__ <- threading.py:652 wait; 3 of 600 real SIGTERMs on
    Python 3.12.3 under load). The window is a few instructions wide, so the real-signal tests above hit it only now and
    then. This test puts the handler inside that window on purpose: it fires the captured handler while a patched
    Event.wait holds the Event's own lock, exactly where the interpreter can interrupt it."""

    def _run_relay_main(self, wakeup_calls):
        from omni_prod.intake import budget, reservation_worker as RW
        handlers, calls = {}, []

        class WaitHoldingItsLock(threading.Event):
            def wait(self, timeout=None):
                if threading.current_thread().name != 'relay-main-under-test':
                    return super().wait(timeout)                   # the interpreter's own events (Thread.start) stay real
                with self._cond:                                  # what Event.wait does first
                    calls.append(timeout)
                    handlers[signal.SIGTERM](signal.SIGTERM, None)    # the signal lands here
                return False

        class Svc:
            def __init__(self, pool): pass
            def relay_once(self, enqueue): return 0
            def reconcile(self): return 0

        db = types.ModuleType('omni_prod.db')
        db.DatabasePool = type('DatabasePool', (), {'__init__': lambda self, url: None, 'close': lambda self: None})
        env = {'OMNI_DATABASE_URL': 'postgresql://fake/db', 'OMNI_REDIS_URL': 'redis://fake:6379/0'}
        result = []

        real_select = __import__('select').select

        def select_with_the_signal(r, w, x, timeout=None):        # the same signal, landing inside a select() wait
            if threading.current_thread().name != 'relay-main-under-test':
                return real_select(r, w, x, timeout)
            handlers[signal.SIGTERM](signal.SIGTERM, None)
            return [], [], []

        def run():
            result.append(RW.relay_main(['maintain', '--loop', '600']))
        with mock.patch.dict(os.environ, env), fake_modules({'omni_prod.db': db}), \
                mock.patch.object(budget, 'ReservationService', Svc), mock.patch.object(threading, 'Event', WaitHoldingItsLock), \
                mock.patch('select.select', select_with_the_signal), \
                mock.patch.object(signal, 'set_wakeup_fd', lambda fd, **kw: wakeup_calls.append(fd) or -1), \
                mock.patch.object(signal, 'signal', lambda sig, h: handlers.__setitem__(sig, h)):
            worker = threading.Thread(target=run, daemon=True, name='relay-main-under-test')     # a deadlock must fail the test, not hang the suite
            worker.start()
            worker.join(10)
            self.assertFalse(worker.is_alive(), 'the stop handler deadlocked on the lock of the wait it interrupted')
        return result

    def test_the_handler_does_not_need_a_lock_the_interrupted_wait_holds(self):
        self.assertEqual(self._run_relay_main([]), [0])

    def test_the_c_level_wakeup_fd_covers_the_gap_before_select_and_is_removed_after(self):
        """The window between the Python-level check and the select() call: only signal.set_wakeup_fd (the C handler writes to
        the pipe itself) makes select() return there. Seen as one hung child in 800 stress runs of the first version."""
        calls = []
        self.assertEqual(self._run_relay_main(calls), [0])
        self.assertEqual(len(calls), 2, calls)
        self.assertGreater(calls[0], 2)                         # the flag's pipe, installed while the loop runs
        self.assertEqual(calls[1], -1)                          # and taken off when it ends

    def test_a_stop_set_before_the_wait_is_still_seen_by_the_wait(self):
        from omni_prod.intake import reservation_worker as RW
        flag = RW._StopFlag()
        self.addCleanup(flag.close)
        flag.set()                                                # a signal that lands just before the wait
        t0 = time.monotonic()
        self.assertTrue(flag.wait(30))
        self.assertLess(time.monotonic() - t0, 5)


class RqExecuteTests(unittest.TestCase):
    """rq_execute is the omni-intake job entry. Its `finally` once carried the signal cleanup of relay_main (commit 2587ecd5, a
    Claude paste error): every job raised NameError there, and a failing job lost its own error behind it. No test called it."""

    def _run(self, execute):
        from omni_prod.intake import reservation_worker as RW
        closed = []
        db = types.ModuleType('omni_prod.db')
        db.DatabasePool = type('DatabasePool', (), {'__init__': lambda self, url: None, 'close': lambda self: closed.append(1)})
        env = {'OMNI_INTAKE_MODEL': '1', 'OMNI_DATABASE_URL': 'postgresql://fake/db'}
        with mock.patch.dict(os.environ, env), fake_modules({'omni_prod.db': db}), \
                mock.patch.object(RW, 'execute_reservation', execute):
            try:
                return RW.rq_execute('res-1'), closed
            except Exception as exc:                     # noqa: BLE001 - the test inspects exactly what came out
                return exc, closed

    def test_a_normal_job_returns_its_result_and_closes_the_pool(self):
        result, closed = self._run(lambda pool, rid: {'ok': True, 'state': 'SETTLED'})
        self.assertEqual(result, {'ok': True, 'state': 'SETTLED'})
        self.assertEqual(closed, [1])

    def test_a_failing_job_raises_its_own_error_and_still_closes_the_pool(self):
        def boom(pool, rid):
            raise ValueError('the real error')
        result, closed = self._run(boom)
        self.assertIsInstance(result, ValueError)
        self.assertEqual(str(result), 'the real error')
        self.assertEqual(closed, [1])


if __name__ == '__main__':
    unittest.main()
