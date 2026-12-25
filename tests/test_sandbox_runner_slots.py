"""How many sandbox runs the runner does at once (OMNI_SANDBOX_PARALLEL_RUNS, default 1), and what a client is told when every
place is taken. The real runner app behind a real server on loopback, the real client, real concurrent requests. What stands in
is run_sandbox (there is no Docker here): it takes a moment and says so."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib import error, request

from omni_prod import remote_sandbox as R

SECRET = 'x' * 40
ROOT = Path(__file__).resolve().parents[1]


class HowMany(unittest.TestCase):
    def test_unset_is_one_and_a_value_that_is_not_a_number_of_runs_is_refused(self):
        for env, runs in (({}, 1), ({'OMNI_SANDBOX_PARALLEL_RUNS': ''}, 1), ({'OMNI_SANDBOX_PARALLEL_RUNS': ' 2 '}, 2)):
            with self.subTest(env):
                self.assertEqual(R.parallel_runs_from_env(env), runs)
        for bad in ('0', '-1', '5', '1.5', 'two', 'true'):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, 'OMNI_SANDBOX_PARALLEL_RUNS'):
                R.parallel_runs_from_env({'OMNI_SANDBOX_PARALLEL_RUNS': bad})

    def test_the_client_says_how_many_the_runner_can_do(self):
        for value, runs in ((None, 1), ('3', 3)):
            with self.subTest(value), mock.patch.dict(os.environ, {'OMNI_SANDBOX_PARALLEL_RUNS': value} if value else {}):
                if value is None:
                    os.environ.pop('OMNI_SANDBOX_PARALLEL_RUNS', None)
                self.assertEqual(R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig('http://x', SECRET)).parallel_runs, runs)

    def test_the_runner_starts_with_that_many_places_and_does_not_start_on_a_wrong_value(self):
        code = 'from omni_prod import sandbox_service as S; print(S._slots._value)'
        for value, said in ((None, '1'), ('2', '2'), ('0', None)):
            env = {k: v for k, v in os.environ.items() if k != 'OMNI_SANDBOX_PARALLEL_RUNS'}
            env.update({'PYTHONPATH': str(ROOT)}, **({'OMNI_SANDBOX_PARALLEL_RUNS': value} if value else {}))
            with self.subTest(value):
                r = subprocess.run([sys.executable, '-c', code], env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.stdout.strip() or None, said, r.stderr[-300:])
                self.assertEqual('OMNI_SANDBOX_PARALLEL_RUNS must be' in r.stderr, said is None)

    def test_with_the_real_numbers_a_waiting_call_ends_as_busy_and_never_as_a_broken_connection(self):
        now, given = [0.0], []

        def runner(req, timeout):
            given.append(timeout)
            now[0] += min(R.SLOT_WAIT_SECONDS, timeout)
            if timeout <= R.SLOT_WAIT_SECONDS:
                raise TimeoutError('timed out')
            raise error.HTTPError(req.full_url, 503, 'busy', {R.BUSY_HEADER: 'busy'}, None)
        client = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig('http://x', SECRET), urlopen=runner)
        clock = SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
        with mock.patch.object(R, 'time', clock), self.assertRaises(R.SandboxBusy):
            client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), 'b1')
        self.assertEqual((given[0], len(given)), (240, 6))
        self.assertGreaterEqual(given[-1], R.LEAST_LEFT_SECONDS)
        self.assertLessEqual(now[0], 240)

    def test_the_runners_container_gets_the_setting_that_its_client_reads(self):
        for path in ('infra/worker-host/docker-compose.yml', 'docker-compose.international.yml'):
            with self.subTest(path):
                text = (ROOT / path).read_text(encoding='utf-8')
                runner = text[text.index('\n  sandbox-runner:\n'):].split('\n\n')[0]
                self.assertIn('OMNI_SANDBOX_PARALLEL_RUNS: ${OMNI_SANDBOX_PARALLEL_RUNS:-1}\n', runner)


class TheRunner(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(R, 'LEAST_LEFT_SECONDS', 0.5))             # the calls of these tests last a second or two

    def serve(self, runs: int, *, slot_wait=R.SLOT_WAIT_SECONDS, seconds=20):
        import uvicorn
        from omni_prod import sandbox_service as V
        self.lock, self.now, self.most, self.ran, self.go = threading.Lock(), 0, 0, [], threading.Event()

        def run_sandbox(*, build_id, **_):
            with self.lock:
                self.now, self.most = self.now + 1, max(self.most, self.now + 1)
                self.ran.append(build_id)
            self.go.wait(20)
            with self.lock:
                self.now -= 1
            if build_id == 'breaks':
                raise RuntimeError('docker broke')
            return SimpleNamespace(returncode=0, stdout=build_id, stderr='')
        for target, name, value in ((V, 'run_sandbox', run_sandbox), (V, '_slots', asyncio.Semaphore(runs)),
                                    (V, 'SLOT_WAIT_SECONDS', slot_wait), (V, '_runner_ready', lambda: (True, 'ready'))):
            self.enterContext(mock.patch.object(target, name, value))
        self.enterContext(mock.patch.dict(os.environ, {'OMNI_SANDBOX_SHARED_SECRET': SECRET}))
        sock = socket.create_server(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(V.app, log_level='critical'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()

        def close():
            self.go.set()
            server.should_exit = True
            thread.join(20)
        self.addCleanup(close)
        self.url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        self.until(lambda: server.started)
        return R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig(self.url, SECRET, timeout_seconds=seconds))

    def until(self, true, seconds=10):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end, 'it did not happen in time')
            time.sleep(0.01)

    def send(self, client, *names):
        out = {}

        def one(name):
            try:
                out[name] = client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), name)['stdout']
            except Exception as exc:
                out[name] = exc
        threads = [threading.Thread(target=one, args=(n,), daemon=True) for n in names]
        for t in threads:
            t.start()
        return out, threads

    def test_as_many_run_at_once_as_the_setting_says_and_no_more(self):
        for runs in (1, 2):
            with self.subTest(runs):
                client = self.serve(runs)
                out, threads = self.send(client, 'b1', 'b2', 'b3')
                self.until(lambda: self.now == runs)
                time.sleep(0.3)                          # room for one more to start, if anything lets it
                self.assertEqual(self.most, runs)
                self.go.set()
                for t in threads:
                    t.join(20)
                self.assertEqual((out, self.most), ({n: n for n in ('b1', 'b2', 'b3')}, runs))

    def test_health_answers_during_a_run(self):
        client = self.serve(1)
        _, threads = self.send(client, 'b1')
        self.until(lambda: self.now == 1)
        with request.urlopen(self.url + '/health', timeout=3) as r:
            self.assertEqual((r.status, self.now), (200, 1))

    def test_a_busy_runner_is_asked_again_and_the_check_runs_once(self):
        client, answers, real = self.serve(1, slot_wait=0.1), [], R.RemoteSandboxRepositoryExecutor._run_once

        def once(self_, *a):
            try:
                return real(self_, *a)
            except R.RemoteSandboxError as exc:
                answers.append(type(exc))
                raise
        with mock.patch.object(R, 'BUSY_PAUSE_SECONDS', 0.05), mock.patch.object(R.RemoteSandboxRepositoryExecutor, '_run_once', once):
            first, a = self.send(client, 'b1')
            self.until(lambda: self.now == 1)
            second, b = self.send(client, 'b2')
            self.until(lambda: len(answers) >= 2)
            self.go.set()
            for t in a + b:
                t.join(20)
        self.assertEqual((first, second, self.ran, set(answers)), ({'b1': 'b1'}, {'b2': 'b2'}, ['b1', 'b2'], {R.SandboxBusy}))

    def test_a_runner_that_stays_busy_ends_inside_the_calls_own_time_with_the_same_words_each_time(self):
        first = self.serve(1, slot_wait=0.05)
        client = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig(self.url, SECRET, timeout_seconds=1.5))
        self.send(first, 'b1')
        self.until(lambda: self.now == 1)
        said = []
        with mock.patch.object(R, 'BUSY_PAUSE_SECONDS', 0.05), self.assertLogs(R.LOG, 'WARNING') as log:
            for name in ('b2', 'b3'):
                began = time.monotonic()
                with self.assertRaises(R.SandboxBusy) as stop:
                    client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), name)
                self.assertLess(time.monotonic() - began, 6)
                said.append(str(stop.exception))
        self.assertEqual(said, ['the sandbox runner was busy and this command did not run to its end'] * 2)      # one failure, not two
        self.assertEqual((self.ran, len(log.output)), (['b1'], 2))

    def test_asking_again_gives_only_the_time_that_is_left(self):
        given = []

        def busy(req, timeout):
            given.append(timeout)
            time.sleep(0.1)
            raise error.HTTPError(req.full_url, 503, 'busy', {R.BUSY_HEADER: 'busy'}, None)
        client = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig('http://x', SECRET, timeout_seconds=1), urlopen=busy)
        with mock.patch.object(R, 'BUSY_PAUSE_SECONDS', 0.05), self.assertRaises(R.SandboxBusy):
            client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), 'b1')
        self.assertGreater(len(given), 2)
        self.assertEqual(given[0], 1)                     # all of it, to the digit
        self.assertEqual(given, sorted(given, reverse=True))
        self.assertLess(given[-1], 0.7)

    def test_a_client_that_cannot_ask_again_waits_as_before(self):
        self.serve(1, slot_wait=0.05)
        client = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig(self.url, SECRET, timeout_seconds=20))
        first, a = self.send(client, 'b1')
        self.until(lambda: self.now == 1)
        body = json.dumps({'repository': {'a.py': 'x = 1\n'}, 'argv': ['python', 'a.py'], 'build_id': 'old'}).encode()
        asked = request.Request(self.url + '/run', data=body, headers={'x-omni-signature': R.sign_body(SECRET, body)})
        threading.Timer(0.6, self.go.set).start()
        with request.urlopen(asked, timeout=20) as r:
            self.assertEqual(json.loads(r.read())['stdout'], 'old')

    def test_a_run_that_breaks_gives_its_place_back_and_is_not_busy(self):
        client = self.serve(1, slot_wait=0.1, seconds=3)
        self.go.set()
        out, threads = self.send(client, 'breaks')
        threads[0].join(20)
        self.assertIs(type(out['breaks']), R.RemoteSandboxError)
        self.assertEqual(client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), 'next')['stdout'], 'next')

    def test_another_503_is_not_taken_for_busy(self):
        def refuse(req, timeout):
            raise error.HTTPError(req.full_url, 503, 'sandbox shared secret not configured', {}, None)
        client = R.RemoteSandboxRepositoryExecutor(R.RemoteSandboxConfig('http://x', SECRET, timeout_seconds=2), urlopen=refuse)
        with self.assertRaisesRegex(R.RemoteSandboxError, r'transport failed \(HTTP 503\)') as said:
            client._run({'a.py': 'x = 1\n'}, ('python', 'a.py'), 'b1')
        self.assertIs(type(said.exception), R.RemoteSandboxError)


if __name__ == '__main__':
    unittest.main()
