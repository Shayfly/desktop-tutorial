"""active_jobs.snapshot(exclude_build_ids=...): the postdeploy crash drill asks the deploy-worker drain gate whether anything
OTHER than its own build is active (follow-up of #661, review SF3, law 9: one gate, not a second query).

Real path: the real snapshot, _db_part and _redis_part. Only the database connection and the RQ classes are replaced by
stand-ins that answer by the table or registry asked (no PostgreSQL or Redis in the general CI job; the same gate on a real
Redis is run by test_worker_deploy_recovery.py when OMNI_TEST_REDIS_URL is set). Mutations: tests/negative_controls/active_jobs_exclude.json.
"""
from __future__ import annotations

import types

import pytest

from omni_prod import active_jobs as A

DRILL = 'bld_drill'


class FakeConn:
    def __init__(self, builds=(), mods=(), intake=(), previews=(), outbox=()):
        self.tables = {'FROM build_jobs': [(i, st, 5) for i, st in builds], 'FROM modification_requests': list(mods),
                       'FROM intake_reservations': list(intake), 'FROM intake_outbox': [(o,) for o in outbox],
                       'FROM project_previews': [(p,) for p in previews]}

    def execute(self, sql):
        rows = next(r for k, r in self.tables.items() if k in sql)
        return types.SimpleNamespace(fetchall=lambda: rows)

    def rollback(self):
        pass


class FakeRedis:
    def __init__(self, started=None, workers=()):
        self.started, self.workers = started or {}, list(workers)

    def ping(self):
        return True

    def scan_iter(self, match=None, count=None):
        return iter(())


def world(monkeypatch, started=None, workers=(), queued=None):
    """RQ stand-ins: `started` = {queue: [job ids]}; `workers` = [(name, state, current job id)]."""
    import rq
    import rq.registry
    started = started or {}

    class Queue:
        def __init__(self, name, connection=None):
            self.name, self.count = name, (queued or {}).get(name, 0)

        @classmethod
        def all(cls, connection=None):
            return [cls(n) for n in started]

    class Registry:
        def __init__(self, queue):
            self.queue = queue

        def get_job_ids(self):
            return list(started.get(self.queue.name, []))

    class Worker:
        def __init__(self, name, state, job):
            self.name, self._state, self._job = name, state, job

        @classmethod
        def all(cls, connection=None):
            return [cls(*w) for w in workers]

        def get_state(self):
            return self._state

        def get_current_job_id(self):
            return self._job

    monkeypatch.setattr(rq, 'Queue', Queue)
    monkeypatch.setattr(rq, 'Worker', Worker)
    monkeypatch.setattr(rq.registry, 'StartedJobRegistry', Registry)
    return FakeRedis()


def snap(monkeypatch, conn, exclude=(DRILL,), **rq):
    return A.snapshot(conn, world(monkeypatch, **rq), exclude_build_ids=exclude)


def test_the_drill_build_alone_is_quiet_across_db_and_rq(monkeypatch):
    s = snap(monkeypatch, FakeConn(builds=[(DRILL, 'running')]), started={'omni-builds': [DRILL]},
             workers=[('w1', 'busy', DRILL)])
    assert s['safe_to_drain'] and s['blocking'] == [] and s['excluded_build_ids'] == [DRILL], s


def test_without_the_exclusion_the_same_state_blocks(monkeypatch):
    """The deploy gate passes no exclusion: the drill's build is a running build like any other."""
    s = snap(monkeypatch, FakeConn(builds=[(DRILL, 'running')]), exclude=(), started={'omni-builds': [DRILL]},
             workers=[('w1', 'busy', DRILL)])
    assert not s['safe_to_drain']
    assert set(s['blocking']) == {f'running_builds:{DRILL}', f'rq_started_jobs:omni-builds:{DRILL}', 'rq_busy_workers:w1'}


@pytest.mark.parametrize('what,kw', [
    ('a customer build running', dict(conn=dict(builds=[(DRILL, 'running'), ('bld_c', 'running')]))),
    ('a customer modification running', dict(conn=dict(builds=[(DRILL, 'running')], mods=[('mod_1', 'RUNNING')]))),
    ('an intake reservation executing', dict(conn=dict(builds=[(DRILL, 'running')], intake=[('res_1', 'EXECUTING')]))),
    ('a preview starting', dict(conn=dict(builds=[(DRILL, 'running')], previews=['prv_1']))),
    ('another RQ job started', dict(conn=dict(builds=[(DRILL, 'running')]), started={'omni-builds': [DRILL, 'bld_c']})),
    ('another worker busy', dict(conn=dict(builds=[(DRILL, 'running')]), workers=[('w1', 'busy', DRILL), ('w2', 'busy', 'bld_c')])),
])
def test_everything_else_still_blocks(monkeypatch, what, kw):
    s = snap(monkeypatch, FakeConn(**kw.pop('conn')), **kw)
    assert not s['safe_to_drain'] and s['blocking'], what
    assert not any(DRILL in b for b in s['blocking']), s['blocking']


def test_a_queued_customer_build_is_reported_not_blocking_and_the_drill_is_not_in_it(monkeypatch):
    s = snap(monkeypatch, FakeConn(builds=[(DRILL, 'queued'), ('bld_q', 'queued')]))
    assert s['queued_builds'] == ['bld_q'] and s['safe_to_drain']


def test_an_unreadable_state_is_never_quiet_even_with_an_exclusion(monkeypatch):
    s = A.snapshot(FakeConn(builds=[(DRILL, 'running')]), None, exclude_build_ids=(DRILL,))
    assert s['unverified'] and not s['safe_to_drain'] and any('OMNI_REDIS_URL' in e for e in s['errors'])
