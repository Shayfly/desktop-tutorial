"""The path of tests/test_hero_translation_worker.py over a REAL Redis and RQ: the job is pickled, queued on omni-intake, run by an RQ worker and
its answer read back. Named without the test_ prefix on purpose: it needs OMNI_TEST_REDIS_URL, fails without it, and intake-budget-pg runs it."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_hero_translation_failure import HEBREW, URL  # noqa: E402
from test_hero_translation_worker import WORKER_ENV, _site  # noqa: E402


def test_the_translation_crosses_a_real_queue_and_leaves_nothing_in_redis(monkeypatch):
    from redis import Redis
    from rq import Queue, SimpleWorker
    from rq.timeouts import TimerDeathPenalty
    from omni_prod import queueing
    url = os.environ['OMNI_TEST_REDIS_URL']
    from rq.results import Result
    real_queue, real_delete_all = queueing.queue, Result.__dict__['delete_all']
    client, store, t, _, calls = _site(monkeypatch)
    monkeypatch.setattr(Result, 'delete_all', real_delete_all)           # _site's fake queue replaces it
    monkeypatch.setenv('OMNI_REDIS_URL', url)
    conn = Redis.from_url(url)
    ran = []

    class InThread(SimpleWorker):                                        # the request runs in a thread of the test client: no signals there
        death_penalty_class = TimerDeathPenalty

        def _install_signal_handlers(self):
            pass

    class Worked:
        def __init__(self, q):
            self.q = q

        def enqueue(self, *args, **options):
            job = self.q.enqueue(*args, **options)
            with monkeypatch.context() as worker:                        # the worker host's environment
                for k, v in WORKER_ENV.items():
                    worker.setenv(k, v)
                InThread([Queue(self.q.name, connection=self.q.connection)], connection=self.q.connection).work(burst=True)
            ran.append(job.id)
            return job

    monkeypatch.setattr(queueing, 'queue', lambda redis_url, name: Worked(real_queue(redis_url, name)))
    r = client.post(URL, json=HEBREW)
    assert r.status_code == 200, r.text
    assert len(ran) == 1 and len(calls) == 1 and len(t.bodies) == 1
    assert conn.keys(f'rq:*{ran[0]}*') == []                            # neither the job nor its result: the customer's words do not stay in Redis
