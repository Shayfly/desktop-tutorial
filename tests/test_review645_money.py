"""Review of #645 (second round), S1 and S2, on the real path: BuildControl -> RoutedModelGateway ->
OpenAICompatibleGateway (only the HTTP transport is a double) -> the reconciler's verdict.

S1: a stream that fails after HTTP 200 was recorded outcome 'error' with metered NULL; reservation_reconciler.verdict
counts only metered values (plus stand-ins and stale unknowns), so a later reconcile or resume recorded $0. It is now
recorded 'unknown', which every reader holds (verdict) or counts (worker_tasks.prior_worker_metered_cost).
S2: the stream bound (3600 s) exceeded the queue job timeout (1200 s); it is now min(3600, time left to the build's stop)."""
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_stage_routing as T  # noqa: E402

from omni_prod import model_gateway as MG  # noqa: E402
from omni_prod import reservation_reconciler as R  # noqa: E402


class _Cur:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *a):
        pass

    def fetchall(self):
        return self.rows


def _routed(wire):
    return T.TheLongAnswerStreams('test_a_model_without_stream_sends_no_stream_field_and_a_bad_value_is_refused').routed(wire)


_OVERLOADED = {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}


class AStreamThatFailsAfterHttp200IsPossiblySpent(unittest.TestCase):
    def failed(self, answer):
        gw = _routed(T._StreamWire(answer))
        with self.assertRaises(MG.ModelGatewayError):
            gw.complete(system='s', user='u', max_tokens=32000, task='architecture')
        (record,) = gw.recorder.records
        return record

    def test_every_way_a_stream_can_fail_after_200_is_recorded_unknown_not_error(self):
        for name, answer in (('error event', T._stream(['x' * 3000], extra=(_OVERLOADED,))),
                             ('cut before message_stop', T._stream(['x' * 3000], stop_event=False))):
            with self.subTest(name):
                record = self.failed(answer)
                self.assertEqual(record.outcome, 'unknown')
                self.assertIsNone(record.metered_cost_usd)
                self.assertGreater(record.authorized_cost_usd, 0)

    def test_the_reconciler_holds_it_then_charges_its_worst_case_never_zero(self):
        record = self.failed(T._stream(['x' * 3000], extra=(_OVERLOADED,)))
        row = lambda stale: (record.outcome, record.metered_cost_usd, record.selection_reason,
                             record.authorized_cost_usd, stale)
        action, total, why = R.verdict(_Cur([row(False)]), 'b')
        self.assertEqual(action, 'hold', why)                      # was ('release', 0, 'nothing metered')
        action, total, why = R.verdict(_Cur([row(True)]), 'b')
        self.assertEqual((action, total), ('release_metered', record.authorized_cost_usd), why)
        self.assertTrue(R.classify(_Cur([row(True)]), 'b')[3])      # and it is a worst-case charge

    def test_a_plain_http_refusal_is_still_an_error_released_at_zero(self):
        """The guard is for the SERVED failure only: an HTTP 429 before any stream was refused, not served."""
        from urllib import error
        import io

        class Wire:
            def urlopen(self, req, timeout=None):
                raise error.HTTPError(req.full_url, 429, 'quota', {}, io.BytesIO(b'{"error": "slow down"}'))
        gw = _routed(Wire())
        with self.assertRaises(MG.ModelGatewayError):
            gw.complete(system='s', user='u', max_tokens=32000, task='architecture')
        self.assertTrue(gw.recorder.records)                          # the 429 is retried: several attempts
        for record in gw.recorder.records:
            self.assertEqual((record.outcome, record.metered_cost_usd), ('error', Decimal('0')))


class TheStreamNeverOutlivesTheBuild(unittest.TestCase):
    def test_the_bound_is_the_shorter_of_the_cap_and_the_time_left(self):
        self.assertEqual(MG.stream_wall_seconds(None), 3600.0)
        self.assertEqual(MG.stream_wall_seconds(lambda: 40.5), 40.5)
        self.assertEqual(MG.stream_wall_seconds(lambda: 99999), 3600.0)
        self.assertEqual(MG.stream_wall_seconds(lambda: -3), 1.0)

    def test_the_router_hands_the_build_clock_to_the_stream_it_reads(self):
        seen = []
        real = MG._read_anthropic_stream

        def spy(resp, *, wall_seconds=None, **kw):
            seen.append(wall_seconds)
            return real(resp, wall_seconds=wall_seconds, **kw)
        gw = _routed(T._StreamWire(T._stream(['{"ok": true}'])))
        gw.time_left = lambda: 123.0
        with mock.patch.object(MG, '_read_anthropic_stream', spy):
            gw.complete(system='s', user='u', max_tokens=32000, task='architecture')
        self.assertEqual(seen, [123.0])

    def test_a_real_build_control_installs_its_time_left_on_the_gateway(self):
        from omni_prod.build_control import BuildControl, install

        class Engine:
            core = type('Core', (), {})()
        gw = _routed(T._StreamWire())
        control = BuildControl(None, 'bld_x', clock=iter([0.0, 100.0, 100.0]).__next__)
        install(Engine(), gw, control)
        self.assertEqual(gw.time_left(), control.stop_at_seconds - 100.0)
        self.assertLess(gw.time_left(), MG.ANTHROPIC_STREAM_WALL_SECONDS)


class AContinuationThatFailsAfterHttp200IsPossiblySpent(unittest.TestCase):
    def test_a_served_failure_of_a_continuation_is_unknown_and_the_reconciler_holds_it(self):
        """Review of #645 (S-d): the continuation's own attempt row was written 'error' with metered NULL, which `classify`
        released at $0. A cut answer, continued by a second request whose stream fails after HTTP 200."""
        gw = _routed(T._StreamWire(T._stream(['x' * 3000], stop='max_tokens'), T._stream(['y' * 100], extra=(_OVERLOADED,))))
        gw.complete(system='s', user='u', max_tokens=32000, task='architecture')            # the first part is returned, the cut says so
        first, cont = gw.recorder.records
        self.assertEqual(first.outcome, 'ok')
        self.assertEqual((cont.outcome, cont.metered_cost_usd), ('unknown', None))
        rows = [(r.outcome, r.metered_cost_usd, r.selection_reason, r.authorized_cost_usd, False) for r in gw.recorder.records]
        self.assertEqual(R.classify(_Cur(rows), 'b')[0], 'hold')


class TheReadNeverBlocksPastTheBound(unittest.TestCase):
    def test_each_read_is_given_the_shorter_of_the_idle_timeout_and_the_time_left(self):
        ticks = iter([0, 0, 0, 40, 40, 70, 70, 95, 95, 99, 99, 99.5, 99.5, 101])
        budgets = []

        class Silent:                      # events trickle in; none ends the stream
            def readline(self):
                return b'event: ping\n'
        with self.assertRaisesRegex(MG.ModelGatewayError, 'bound'):
            MG._read_anthropic_stream(Silent(), wall_seconds=100, idle_seconds=300, clock=lambda: next(ticks),
                                      on_read_budget=budgets.append)
        self.assertEqual(budgets, [100, 60, 30, 5, 1, 0.5])

    def test_a_real_socket_that_stalls_is_cut_at_the_bound_not_at_the_idle_timeout(self):
        """Before: the wall clock was read between reads only, so a stall lasted the whole 300 s socket timeout."""
        import socket
        import threading
        import time
        from urllib import request
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)

        def serve():
            conn, _ = srv.accept()
            conn.recv(65536)
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n'
                         b'data: {"type": "message_start", "message": {"id": "m", "model": "x", "usage": {}}}\n\n')
            time.sleep(8)                  # then silence
            conn.close()
        threading.Thread(target=serve, daemon=True).start()
        opener = request.build_opener(request.ProxyHandler({}))
        req = request.Request(f'http://127.0.0.1:{srv.getsockname()[1]}/', data=b'{}', method='POST')
        started = time.monotonic()
        with opener.open(req, timeout=300) as resp:
            sock = MG._socket_of(resp)
            self.assertIsNotNone(sock)
            with self.assertRaises(Exception):
                MG._read_anthropic_stream(resp, wall_seconds=1.5, idle_seconds=300, on_read_budget=sock.settimeout)
        self.assertLess(time.monotonic() - started, 5)
        srv.close()


if __name__ == '__main__':
    unittest.main()
