"""OMNI_VISUAL_REVIEW_GEMINI is read strictly (CLAUDE.md section 3: an unknown flag value raises, never a silent off).

Real path: omni_prod/visual_review_route.py, the only reader of the flag, with the process environment patched.
It is off by default: nothing here turns the A7 route on anywhere but inside the test.
Mutations: tests/negative_controls/a7_port.json (NC-D1, NC-D2)."""
import os
import unittest
from unittest import mock

from omni_prod import visual_review_route as V


def read(value):
    env = dict(os.environ)
    env.pop(V.FLAG, None)
    if value is not None:
        env[V.FLAG] = value
    with mock.patch.dict(os.environ, env, clear=True):
        return V.enabled(), V.visual_review_task()


class TheFlagIsReadStrictly(unittest.TestCase):
    def test_unset_and_empty_are_off_and_keep_the_review_task(self):
        for value in (None, '', '   '):
            with self.subTest(value=value):
                self.assertEqual(read(value), (False, 'review'))

    def test_every_known_value_is_read(self):
        for value in ('1', 'true', 'on', 'yes', 'TRUE', ' On ', 'Yes'):
            with self.subTest(value=value):
                self.assertEqual(read(value), (True, 'visual_review'))
        for value in ('0', 'false', 'off', 'no', 'FALSE', ' Off ', 'No'):
            with self.subTest(value=value):
                self.assertEqual(read(value), (False, 'review'))

    def test_an_unknown_value_raises_and_names_the_value(self):
        for value in ('2', 'enabled', 'tru', 'y', 'onn', '1.0', 'gemini'):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    read(value)
                self.assertIn(repr(value), str(caught.exception))
                self.assertIn(V.FLAG, str(caught.exception))

    def test_the_flag_is_not_read_in_the_site_auth_identity_file(self):
        # feature_flags.py is in SITE_AUTH_FILES (.github/workflows/identity.yml): a change there makes the
        # site_auth_v2 identity gate blocking, and its import is stripped by the identity tool in every file using it
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        self.assertIn('omni_prod/feature_flags.py', (root / '.github' / 'workflows' / 'identity.yml').read_text())
        self.assertNotIn(V.FLAG, (root / 'omni_prod' / 'feature_flags.py').read_text(encoding='utf-8'))


class AnUnknownValueStopsBeforeAnyBuild(unittest.TestCase):
    """2026-11-25: the flag was read per build, after the paid asset stage, and the rehearsal swallowed the error and
    built without G-APPLE. Now the worker reads it at start (omni_prod/worker.main, where OMNI_WORKER_TTL_SECONDS and
    OMNI_WORKER_QUEUES are checked) and the rehearsal before its components. Real path: worker.main with fake redis and
    rq modules (as tests/test_worker_entrypoint.py does); rehearsal.run with a stand-in investor_app module (no fastapi)."""

    def worker_events(self, value):
        import sys
        import types
        from omni_prod import worker
        events = []

        class FakeRedis:
            @staticmethod
            def from_url(url):
                events.append('connect')
                return object()

        class FakeQueue:
            def __init__(self, name, connection):
                self.name, self.key = name, 'rq:queue:' + name

        class FakeWorker:
            def __init__(self, queues, connection, worker_ttl):
                events.append('worker')
                self.dequeue_timeout = worker_ttl - 15

            def work(self, **kwargs):
                events.append('work')

        fake_redis, fake_rq = types.ModuleType('redis'), types.ModuleType('rq')
        fake_redis.Redis = FakeRedis
        fake_rq.Queue, fake_rq.Worker = FakeQueue, FakeWorker
        env = {'OMNI_REDIS_URL': 'redis://example/0'}
        with mock.patch.dict(sys.modules, {'redis': fake_redis, 'rq': fake_rq}), \
                mock.patch.dict(os.environ, env), mock.patch.object(worker, 'absorb_stale_consumers', lambda c, k: 0), \
                mock.patch('builtins.print') as said:
            os.environ.pop(V.FLAG, None)
            if value is not None:
                os.environ[V.FLAG] = value
            try:
                worker.main()
            finally:
                lines = [str(c.args[0]) for c in said.call_args_list]
        return events, lines

    def test_the_worker_refuses_to_start_on_an_unknown_value(self):
        with self.assertRaisesRegex(ValueError, V.FLAG):
            self.worker_events('enabled')

    def test_the_worker_starts_and_says_the_value(self):
        for value, said in ((None, 'off'), ('1', 'on'), ('off', 'off')):
            with self.subTest(value=value):
                events, lines = self.worker_events(value)
                self.assertEqual(events, ['connect', 'worker', 'work'])
                self.assertTrue(any(line.endswith(f'{V.FLAG}: {said}') for line in lines), lines)

    def test_the_rehearsal_stops_loudly_before_its_components(self):
        import sys
        import types
        from omni_prod import rehearsal
        called = []
        stand_in = types.ModuleType('omni_prod.investor_app')
        stand_in._live_components = lambda: called.append('components')
        env = {k: v for k, v in os.environ.items() if k != V.FLAG}
        with mock.patch.dict(sys.modules, {'omni_prod.investor_app': stand_in}), \
                mock.patch.dict(os.environ, {**env, V.FLAG: 'enabled'}, clear=True):
            with self.assertRaisesRegex(ValueError, V.FLAG):
                rehearsal.run('אתר לבית קפה')
        self.assertEqual(called, [])


if __name__ == '__main__':
    unittest.main()
