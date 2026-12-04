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
            gw.complete(system='s', user='u', max_tokens=32000)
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
            gw.complete(system='s', user='u', max_tokens=32000)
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
            gw.complete(system='s', user='u', max_tokens=32000)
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


if __name__ == '__main__':
    unittest.main()
