"""2026-12-23, the card "הדמות שלך, לפני הבנייה" on the site: every preview from a Hebrew request answered "the translation step did not succeed".
The site's log: `IMAGE_PROMPT_TRANSLATION_FAILED ModelGatewayError: no eligible model route (local-coder: quality unknown ...)`: the API host has no
model catalog, only the worker has. These run the REAL endpoint, `worker_translator`, the job `rq_translate`, `gateway_translator` and
`_routed_gateway()` (catalog, router, policy), with the catalog and the policy present ONLY while the job runs, as on the two hosts. The fakes are
the HTTP transport and the queue object (tests/hero_translation_redis_check.py runs the same path over a real Redis and RQ)."""
import json
import logging
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_game_hero_preview import BODY, PHOTO, URL, _client  # noqa: E402
from test_hero_translation_failure import CATALOG, HEBREW, _REAL, _Resp, _transport  # noqa: E402

WORKER_ENV = {'OMNI_MODEL_CATALOG_JSON': CATALOG, 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1',
              'OMNI_EXTERNAL_BUDGET_USD': '0.50', 'OMNI_EXTERNAL_CALLS_PER_BUILD': '20', 'OMNI_INTAKE_MODEL': '1',
              **{item['api_key_env']: 'test-placeholder-not-a-key' for item in json.loads(CATALOG)}}


class Job:
    def __init__(self, status, value):
        self.status, self.value, self.deleted, self.reads, self.id = status, value, False, 0, 'job-1'

    def get_status(self):
        self.reads += 1
        if self.status == 'expired':
            from rq.exceptions import InvalidJobOperation
            raise InvalidJobOperation('no status')
        return self.status

    def return_value(self, refresh=False):
        return self.value

    def delete(self):
        self.deleted = True


class Queue:
    """Stands for the RQ queue: the job runs at enqueue, under the worker's environment, which is taken away again after it."""
    def __init__(self, monkeypatch, *, env=WORKER_ENV, runs=True, broken=False, unrun='queued'):
        self.mp, self.env, self.runs, self.broken, self.sent, self.jobs, self.names = monkeypatch, env, runs, broken, [], [], []
        self.unrun, self.results_deleted = unrun, []
        monkeypatch.setattr('rq.results.Result.delete_all', lambda job: self.results_deleted.append(job.id))

    def __call__(self, redis_url, queue_name):
        self.names.append(queue_name)
        return self

    def enqueue(self, func, *args, **options):
        if self.broken:
            raise ConnectionError('redis is down')
        self.sent.append((func, args, options))
        job = Job(self.unrun, None)
        if self.runs:
            import importlib
            module, name = func.rsplit('.', 1)
            with self.mp.context() as worker:
                for k, v in self.env.items():
                    worker.setenv(k, v)
                job = Job('finished', getattr(importlib.import_module(module), name)(*args))
        self.jobs.append(job)
        return job


def _site(monkeypatch, *, mode='ok', **queue_options):
    """The API host as it is on Vercel: no catalog, no model key, the worker route on."""
    from omni_prod import investor_app as IA
    client, store, t = _client(monkeypatch)
    monkeypatch.setattr(IA, '_routed_gateway', _REAL)
    for k in WORKER_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('OMNI_INTAKE_VIA_WORKER', '1')
    monkeypatch.setenv('OMNI_REDIS_URL', 'redis://unused.invalid:6379/0')
    queue = Queue(monkeypatch, **queue_options)
    monkeypatch.setattr('omni_prod.queueing.queue', queue)
    calls = []
    monkeypatch.setattr('urllib.request.urlopen', _transport(mode, calls))
    return client, store, t, queue, calls


def test_the_hero_is_made_on_a_host_without_a_model_catalog_and_only_the_text_goes_to_the_worker(monkeypatch):
    client, store, t, queue, calls = _site(monkeypatch)
    r = client.post(URL, json=HEBREW)
    assert r.status_code == 200, r.text
    assert len(calls) == 1 and len(t.bodies) == 1                       # one translation on the worker, one picture from the API
    assert 'a smiling child holding a red kite' in json.dumps(t.bodies[0])
    (func, args, options), = queue.sent
    assert func == 'omni_prod.hero_translation.rq_translate' and queue.names == ['omni-intake']
    assert [type(a) for a in args] == [str, str, int, float] and PHOTO[0] not in [str(a).encode() for a in args]
    import base64
    assert all(base64.b64encode(PHOTO[0]).decode() not in str(a) for a in args)
    assert options['description'] == 'hero preview translation'         # RQ logs the description, and by default it holds the arguments
    assert options['ttl'] == 40 and options['result_ttl'] == 120 and options['failure_ttl'] == 120
    assert queue.jobs[0].deleted and queue.results_deleted == ['job-1'] and queue.jobs[0].reads == 1
    assert 0 < args[3] - time.time() <= 28                             # the worker stops before the site does


def test_a_request_in_english_and_a_kept_hero_ask_the_worker_for_nothing(monkeypatch):
    client, store, t, queue, calls = _site(monkeypatch)
    assert client.post(URL, json=BODY).status_code == 200 and queue.sent == []
    assert client.post(URL, json=HEBREW).json()['reused'] is True and queue.sent == [] and calls == []


@pytest.mark.parametrize('case,said', [('late', 'no answer from the worker within 30 s'), ('down', 'the worker queue failed: ConnectionError'),
                                       ('off', 'intake model disabled on the worker'), ('refused', 'model refused'), ('expired', 'no answer from the worker within 30 s')],
                         ids=['late', 'down', 'off', 'refused', 'expired'])
def test_a_translation_the_worker_did_not_give_is_said_logged_and_no_picture_is_asked(monkeypatch, caplog, case, said):
    from omni_prod import hero_translation as HT
    options = {'late': {'runs': False}, 'down': {'broken': True}, 'off': {'env': {**WORKER_ENV, 'OMNI_INTAKE_MODEL': '0'}}, 'refused': {},
               'expired': {'runs': False, 'unrun': 'expired'}}[case]
    client, store, t, queue, calls = _site(monkeypatch, mode='refusal' if case == 'refused' else 'ok', **options)
    now = [0.0]
    real = HT.worker_translator
    monkeypatch.setattr(HT, 'worker_translator', lambda *a, **k: real(*a, **k, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0]))
    caplog.set_level(logging.ERROR)
    r = client.post(URL, json=HEBREW)
    assert r.status_code == 422 and r.json()['detail']['messages']['he'].startswith('שלב תרגום התיאור לא הצליח')
    assert t.bodies == [] and [k for k in store.objects if '/consent-' not in k] == []
    assert any(m.startswith('IMAGE_PROMPT_TRANSLATION_FAILED') and said in m for m in (rec.getMessage() for rec in caplog.records))
    assert all(HEBREW['description'] not in rec.getMessage() for rec in caplog.records)
    if case == 'late':
        assert queue.jobs[0].deleted and now[0] < 31            # the wait ended, and the job does not stay in the queue


def _job(monkeypatch, transport, *, deadline):
    """The job alone, on the worker's environment, with the real router over `transport`."""
    from omni_prod import hero_translation as HT
    from omni_prod import investor_app as IA
    monkeypatch.setattr(IA, '_routed_gateway', _REAL)
    for k, v in WORKER_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr('urllib.request.urlopen', transport)
    return HT.rq_translate(HEBREW['description'], '', 500, deadline)


def test_a_slow_provider_is_not_followed_by_a_second_paid_route_after_the_site_stopped_waiting(monkeypatch):
    now, asked = [1000.0], []
    monkeypatch.setattr('omni_prod.hero_translation.time.time', lambda: now[0])

    def hangs(req, timeout=None):
        asked.append(timeout)
        now[0] += timeout                                                # the socket gives up exactly at its timeout
        raise TimeoutError('timed out')
    out = _job(monkeypatch, hangs, deadline=1028.0)
    assert out['ok'] is False and asked == [28.0]


def test_an_answer_that_comes_too_late_is_not_stored(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr('omni_prod.hero_translation.time.time', lambda: now[0])
    good = _transport('ok', [])

    def slow(req, timeout=None):
        now[0] += 100
        return good(req, timeout)
    out = _job(monkeypatch, slow, deadline=1028.0)
    assert out == {'ok': False, 'details': ['the translation came after the site stopped waiting']}


def test_a_cut_answer_is_not_continued_after_the_site_stopped_waiting(monkeypatch):
    now, asked = [1000.0], []
    monkeypatch.setattr('omni_prod.hero_translation.time.time', lambda: now[0])
    good = _transport('ok', [])

    def cut(req, timeout=None):
        asked.append(timeout)
        now[0] += 10
        doc = json.loads(good(req, timeout).getvalue())
        doc['choices'][0]['finish_reason'] = doc['stop_reason'] = 'length'
        return _Resp(json.dumps(doc).encode())
    out = _job(monkeypatch, cut, deadline=1028.0)
    assert asked == [28.0, 18.0, 8.0]                                   # the first request and two continuations; none after 1028
    assert out['ok'] is False
