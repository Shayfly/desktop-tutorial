"""A slow led call is waited for, never paid for twice (2026-12-25).

Reproduced with a mock provider on real PostgreSQL (`tests/test_intake_budget_pg.py::SlowLedCallTests`): a led call that took longer than
OMNI_INTAKE_WAIT_SECONDS was read as a failed one, the model was asked again on two more reservations, all three were settled and paid, and the customer
still read "המודל לא ענה הפעם". These tests hold the rules without a database: the real supervisor and the real `ReservedWorkerInterpreter`, a
reservation service whose call ends at a given second, and a clock that only the waiting moves. No provider is called.
"""
from __future__ import annotations

import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_led_conversation as L  # noqa: E402

from omni_prod.intake import budget as B  # noqa: E402
from omni_prod.intake import model_led as ML  # noqa: E402
from omni_prod.intake import provider_chain as PC  # noqa: E402
from omni_prod.intake import worker_route as W  # noqa: E402

REPLY = L.reply('הבנתי: אתר למסעדה בית הזית. איזה סגנון תרצו?')


class Service(L.LedService):
    """The n-th reservation ends `ends[n]` seconds after it was made: with the model's answer, or (`ok` False) as a real failure."""

    def __init__(self, *calls):
        super().__init__([])
        self.calls, self.now, self.made, self.reads = calls, 0.0, {}, 0

    def reserve(self, **kw):
        row = super().reserve(**kw)
        self.made.setdefault(row.id, self.now)
        return row

    def get(self, rid, account_id=None):
        self.reads += 1
        ends, ok = self.calls[min(int(rid.replace('irs_led', '')), len(self.calls) - 1)]
        if ends is None or self.now < self.made[rid] + ends:
            return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.EXECUTING)
        if ok:
            return L._settled_as(rid, '0.012', REPLY)
        return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.SETTLED, B.ESTIMATED, Decimal('0.012'), None, None, 'x', 'x',
                             {'ok': False, 'raw': None, 'error': 'ModelGatewayError: the provider failed'})


class ASlowLedCall(unittest.TestCase):
    alive = staticmethod(lambda now: False)          # is a worker of the queue alive at this second?

    def turn(self, *calls):
        from omni_prod.conversation import supervisor as S
        svc = Service(*calls)

        def sleep(seconds):
            svc.now += seconds

        def enqueue(rid):
            return None
        enqueue.worker_alive = lambda: self.alive(svc.now)

        class Route(W.ReservedWorkerInterpreter):
            def __init__(self, *a, **kw):
                super().__init__(*a, **{**kw, 'sleep': sleep, 'clock': lambda: svc.now})
        with L.T._env('owner_led', **L.ENV, **L.H_TheMoney.MODEL_ON), mock.patch.object(W, 'ReservedWorkerInterpreter', Route):
            base = L.R._Supervisor(L.H.ScriptedModel())
            sup = S.ConversationSupervisor(briefs=base.briefs, store=base.store, reservations=svc, enqueue=enqueue)
            with self.assertLogs('omni_prod', 'INFO') as logs:
                out = sup.turn(project_id=L.PROJECT, account_id=L.OWNER_ACCOUNT_ID, message=L.SITE, lang='he', request_key='rk')
        return out, svc, '\n'.join(logs.output)

    def test_a_an_answer_after_the_configured_wait_is_the_reply_and_is_paid_once(self):
        out, svc, logs = self.turn((40.0, True))
        self.assertEqual((len(svc.reserved), out.reply), (1, REPLY['reply']))
        self.assertNotIn('LED_RETRY', logs)

    def test_b_a_call_that_never_ends_is_bounded_said_loudly_and_opens_no_second_call(self):
        out, svc, logs = self.turn((None, True))
        self.assertEqual(len(svc.reserved), 1)
        self.assertEqual(out.reply, ML.NO_ANSWER['he'][0])
        self.assertLessEqual(svc.now, ML.LED_TURN_WAIT_SECONDS + 1)
        self.assertIn('INTAKE_REPLY_NOT_IN_TIME reservation=irs_led0 state=EXECUTING', logs)
        self.assertIn('INTAKE_MODEL_FALLBACK led=1', logs)
        self.assertEqual(out.cost_state, 'PENDING')                  # the cost of the call is unknown yet, never a silent zero

    def test_c_a_real_failure_is_asked_again_within_the_same_wait(self):
        out, svc, _logs = self.turn((20.0, False), (30.0, True))
        self.assertEqual((len(svc.reserved), out.reply), (2, REPLY['reply']))
        out, svc, _logs = self.turn((40.0, False), (None, True))     # the second call has only what is left of the turn's one wait
        self.assertEqual(len(svc.reserved), 2)
        self.assertLessEqual(svc.now, ML.LED_TURN_WAIT_SECONDS + 1)

    def test_d_a_failure_with_no_time_left_for_an_answer_opens_no_new_paid_call(self):
        _out, svc, logs = self.turn((ML.LED_TURN_WAIT_SECONDS - 5, False), (1.0, True))
        self.assertEqual(len(svc.reserved), 1)
        self.assertIn('LED_RETRY_NO_TIME', logs)

    def test_e_the_wait_covers_a_whole_call_of_the_worker_and_ends_before_the_request_is_cut(self):
        import json
        from pathlib import Path
        cut = json.loads((Path(__file__).resolve().parent.parent / 'vercel.json').read_text())['functions']['app.py']['maxDuration']
        self.assertGreaterEqual(ML.LED_TURN_WAIT_SECONDS, PC.CHAIN_DEADLINE_SECONDS + 20)      # and time in the queue of the one worker
        self.assertLessEqual(ML.LED_TURN_WAIT_SECONDS + 20, cut)     # the rest of the request

    def test_h_a_call_the_worker_never_took_is_taken_back(self):
        taken = []

        def release(svc, rid, *, reason):
            taken.append((rid, reason))
            return True
        real = Service.get

        def queued(svc, rid, account_id=None):
            row = real(svc, rid, account_id)
            return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.RESERVED) if row.state == B.EXECUTING else row
        with mock.patch.object(Service, 'release', release, create=True), mock.patch.object(Service, 'get', queued):
            out, svc, logs = self.turn((None, True))
        self.assertEqual(taken, [('irs_led0', W.NOT_TAKEN)])
        self.assertEqual((len(svc.reserved), out.reply), (1, ML.NO_ANSWER['he'][0]))
        self.assertIn('state=RELEASED waited_s=30', logs)            # said after 30 s, not after the whole wait of the turn
        self.assertLess(svc.now, W.NOT_TAKEN_SECONDS + 1)

    def test_j_a_call_taken_at_the_moment_of_giving_up_is_waited_for_and_its_cost_is_not_zero(self):
        real = Service.get

        def run(ends):
            taken = []

            def release(svc, rid, *, reason):
                taken.append(rid)
                return False                                         # the worker was faster: the database refuses to take the call back

            def get(svc, rid, account_id=None):
                row = real(svc, rid, account_id)
                state = B.CLAIMED if not taken and svc.now > 5 else B.RESERVED
                return row if taken or row.state != B.EXECUTING else B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'),
                                                                                   state if ends is None else B.RESERVED)
            with mock.patch.object(Service, 'release', release, create=True), mock.patch.object(Service, 'get', get):
                return self.turn((ends, True)) + (taken,)
        out, svc, _logs, taken = run(60.0)
        self.assertEqual((taken, len(svc.reserved), out.reply), (['irs_led0'], 1, REPLY['reply']))
        out, svc, logs, taken = run(None)                            # claimed and stuck there, then taken: never answered in time
        self.assertEqual((taken, len(svc.reserved), out.cost_state), (['irs_led0'], 1, 'PENDING'))
        self.assertIn('state=EXECUTING', logs)

    def queue_for(self, seconds, ends, alive):
        """A turn whose call waits in the queue for `seconds` and is then taken."""
        real, taken, asked = Service.get, [], []

        def release(svc, rid, *, reason):
            taken.append(svc.now)
            return True

        def get(svc, rid, account_id=None):
            row = real(svc, rid, account_id)
            waiting = row.state == B.EXECUTING and svc.now < seconds
            return B.Reservation(rid, 'k', 'a', 'p', 'production', None, Decimal('0.004'), B.RESERVED) if waiting else row

        def asked_alive(now):
            asked.append(now)
            return alive(now)
        with mock.patch.object(Service, 'release', release, create=True), mock.patch.object(Service, 'get', get), \
                mock.patch.object(self, 'alive', asked_alive):
            return self.turn((ends, True)) + (taken, asked)

    def test_k_behind_a_busy_worker_the_second_customer_is_answered_and_not_refused(self):
        out, svc, _logs, taken, asked = self.queue_for(55.0, 85.0, lambda now: True)
        self.assertEqual((taken, len(svc.reserved), out.reply), ([], 1, REPLY['reply']))
        self.assertEqual(len(asked), 3)                              # at 30, 40 and 50 s: not at every read of the reservation

    def test_l_a_worker_that_stops_meanwhile_is_noticed_before_the_end_of_the_wait(self):
        out, svc, _logs, taken, _asked = self.queue_for(1000.0, None, lambda now: now < 45)
        self.assertEqual((len(taken), len(svc.reserved), out.reply), (1, 1, ML.NO_ANSWER['he'][0]))
        self.assertLess(svc.now, 45 + W.WORKER_CHECK_EVERY_SECONDS + 1)

    def test_m_not_being_able_to_ask_about_the_worker_is_no_reason_to_give_up_early(self):
        def broken(now):
            raise ConnectionError('redis')
        out, svc, logs, taken, _asked = self.queue_for(55.0, 85.0, broken)
        self.assertEqual((taken, out.reply), ([], REPLY['reply']))
        self.assertIn('INTAKE_WORKER_UNKNOWN', logs)
        out, svc, logs, taken, _asked = self.queue_for(1000.0, None, broken)
        self.assertEqual(len(taken), 1)                              # and the turn's own wait still ends it, unpaid
        self.assertLessEqual(svc.now, ML.LED_TURN_WAIT_SECONDS + 1)

    def test_n_a_redis_that_hangs_holds_the_turn_for_a_moment_only(self):
        import socket
        import time
        with socket.socket() as hung:                                # accepts the connection and never answers
            hung.bind(('127.0.0.1', 0))
            hung.listen(5)
            began = time.monotonic()
            with self.assertRaises(Exception):
                W.rq_enqueue(f'redis://127.0.0.1:{hung.getsockname()[1]}/0').worker_alive()
        took = time.monotonic() - began
        self.assertLess(took, 4)
        self.assertLess(ML.LED_TURN_WAIT_SECONDS + took + 10, 120)   # the last question asked just before the end of the wait

    def test_i_a_call_the_worker_has_taken_is_waited_for_past_that_time(self):
        out, svc, _logs = self.turn((W.NOT_TAKEN_SECONDS + 40, True))
        self.assertEqual((len(svc.reserved), out.reply), (1, REPLY['reply']))

    def test_g_a_call_that_has_not_ended_is_not_a_failure_and_one_that_ended_without_an_answer_is(self):
        from types import SimpleNamespace as N
        call = dict(limit=None, reservation_id='irs_1', interpreter='deterministic', reply='', dropped=['model reply not available in time'])
        self.assertFalse(ML.retry_wanted(N(**call, cost_state='PENDING')))
        self.assertTrue(ML.retry_wanted(N(**call, cost_state=B.COST_UNKNOWN)))


class ThePollOfAReservation(unittest.TestCase):
    def wait(self, ends, seconds):
        svc = Service((ends, True))
        svc.made['irs_led0'] = 0.0

        def sleep(s):
            svc.now += s
        row = B.wait_until_final(svc, 'irs_led0', account_id='a', seconds=seconds, sleep=sleep, clock=lambda: svc.now)
        return row, svc

    def test_f_an_answer_is_noticed_within_a_tenth_of_a_second_and_a_long_wait_returns_to_the_slow_step(self):
        row, svc = self.wait(5.11, 80.0)
        self.assertEqual(row.state, B.SETTLED)
        self.assertLess(svc.now - 5.11, 0.11)
        row, svc = self.wait(None, 80.0)
        self.assertEqual(row.state, B.EXECUTING)
        self.assertLessEqual(svc.reads, 340)                         # 267 with the old step; a tenth of a second throughout would be 800


if __name__ == '__main__':
    unittest.main()
