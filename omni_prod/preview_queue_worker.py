"""Warehouse 82: the worker of a Preview's table queue. Run next to the preview's worker, with the Preview's environment:

    VERCEL_ENV=preview OMNI_PREVIEW_TABLE_QUEUE=on python -m omni_prod.preview_queue_worker --max-seconds 3600

It never runs against Production: it needs VERCEL_ENV=preview and `preview_isolation.apply()` must point the process at the
preview's own branch database; anything else exits 2. Every loop is bounded (--max-seconds) and every failure is printed.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

from . import preview_build_queue as queue

LOG = logging.getLogger('omni_prod.preview_queue_worker')
EXHAUSTED_CODE = 'worker_lost'


def run_pass(pool, worker_id: str, run, close, *, lease_seconds: int = queue.DEFAULT_LEASE_SECONDS,
             max_attempts: int = queue.DEFAULT_MAX_ATTEMPTS, limit: int = 20) -> dict:
    """One bounded pass. run(build_id) executes a build; close(build_id) closes one that used all its attempts."""
    done, failed = [], []
    for _ in range(limit):
        build_id = queue.claim(pool, worker_id, lease_seconds=lease_seconds, max_attempts=max_attempts)
        if build_id is None:
            break
        try:
            run(build_id)
        except Exception as exc:       # the claim stays; it expires and the row is retried, up to max_attempts
            LOG.error('preview queue: build %s failed in the worker: %s: %s', build_id, type(exc).__name__, exc)
            failed.append(build_id)
            continue
        queue.finish(pool, build_id, worker_id)
        done.append(build_id)
    closed = []
    for build_id in queue.take_exhausted(pool, max_attempts=max_attempts):
        try:
            close(build_id)
            closed.append(build_id)
        except Exception as exc:
            LOG.error('preview queue: build %s used every attempt and could not be closed: %s', build_id, exc)
    return {'done': done, 'failed': failed, 'closed': closed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--max-seconds', type=float, default=3600.0, help='the loop ends after this long (bounded)')
    ap.add_argument('--poll-seconds', type=float, default=5.0)
    ap.add_argument('--worker-id', default=f'preview-worker-{os.getpid()}')
    args = ap.parse_args(argv)
    if os.environ.get('VERCEL_ENV') != 'preview':
        print('preview_queue_worker: VERCEL_ENV=preview is required; this worker never serves Production', file=sys.stderr)
        return 2
    try:
        if queue.flag_value() != 'on':
            print(f'preview_queue_worker: {queue.FLAG}=on is required', file=sys.stderr)
            return 2
    except ValueError as exc:
        print(f'preview_queue_worker: {exc}', file=sys.stderr)
        return 2
    from . import preview_isolation
    if preview_isolation.apply() != 'branch':
        print('preview_queue_worker: no separate preview database (DB2_DATABASE_URL); refusing to start', file=sys.stderr)
        return 2
    from .investor_app import _v28, _v28_pool
    from .job_repository import PostgresBuildRepository
    from .models import BuildStatus
    from .worker_tasks import execute_live_build_job
    if _v28_pool is None:
        print('preview_queue_worker: needs OMNI_CREATOR_PERSISTENCE=postgres', file=sys.stderr)
        return 2
    jobs = PostgresBuildRepository(_v28_pool)

    def close(build_id: str) -> None:
        jobs.transition(build_id=build_id, expected=BuildStatus.QUEUED, target=BuildStatus.FAILED,
                        error_code=EXHAUSTED_CODE,
                        error_message='The preview worker used every attempt without finishing the build.')
        _v28.subscriptions.release(build_id=build_id)

    deadline = time.monotonic() + args.max_seconds
    while time.monotonic() < deadline:
        result = run_pass(_v28_pool, args.worker_id, execute_live_build_job, close)
        print(f'preview_queue_worker: {result}', flush=True)
        time.sleep(args.poll_seconds)
    return 0


if __name__ == '__main__':
    sys.exit(main())
