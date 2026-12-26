from __future__ import annotations

from . import idle_gate

BUILD_QUEUE = "omni-builds"
# Preview launches need a worker with Docker access (infra/worker-host:
# preview-worker); the build worker has none, so they get their own queue.
PREVIEW_QUEUE = "omni-previews"

def redis_connection(
    redis_url: str,
    *,
    socket_timeout_seconds: float = 5.0,
    connect_timeout_seconds: float = 5.0,
):
    from redis import Redis
    return Redis.from_url(
        redis_url,
        socket_timeout=socket_timeout_seconds,
        socket_connect_timeout=connect_timeout_seconds,
        health_check_interval=30,
        retry_on_timeout=True,
        decode_responses=False,
    )

# S13.4: long media renders. The row in media_render_jobs (omni_prod/media_queue.py) is the truth; this RQ queue only
# carries the wake-up, in its own worker process, one job at a time, so a render never takes the build queue's worker.
MEDIA_QUEUE = "omni-media"

PREVIEW_HOST_QUEUE_PREFIX = "omni-preview-host-"

def preview_host_queue(runtime_host: str) -> str:
    """M3 Rev2: per-host queue for preview stop/cleanup tasks.

    A preview container and its bind-mounted source directory live on the
    worker host that launched it. A stop task picked up by any other worker
    would talk to the wrong Docker daemon and the wrong filesystem. Every
    worker that launches previews must therefore also consume its own host
    queue:  rq worker omni-builds omni-preview-host-$OMNI_PREVIEW_RUNTIME_HOST
    """
    safe = ''.join(c if (c.isalnum() or c in '-_.') else '-' for c in runtime_host.strip())
    if not safe:
        raise ValueError('runtime_host is required for a host-scoped queue')
    return PREVIEW_HOST_QUEUE_PREFIX + safe[:120]

# The time a build may take, in one place (the owner, 2026-11-16: "the worker dies in the middle of a build").
# Production, 2026-11-16: bld_426addd3 and bld_0e142230 were both killed 15 minutes after they started -- the queue's
# 900-second job timeout -- in repair round 5-6, with no terminal state written: the customer watched a build that
# "stopped responding" until the 45-minute janitor failed it as worker_lost. A build now ends ITSELF, in order:
#   BUILD_REPAIR_UNTIL_SECONDS   no new repair round starts after this; the best version so far is judged as usual
#   BUILD_STOP_AT_SECONDS        the next step boundary raises BuildDeadline: FAILED build_timeout, settled, said
#   BUILD_JOB_TIMEOUT_SECONDS    the queue's own limit, the last resort; it must never be the one that ends a build
# The longest accepted build of 2026-11-13..15 took 8:57 (3 repair rounds); the repair budget leaves 4 minutes more.
BUILD_REPAIR_UNTIL_SECONDS = 780
BUILD_STOP_AT_SECONDS = 1020
BUILD_JOB_TIMEOUT_SECONDS = 1200
if not 0 < BUILD_REPAIR_UNTIL_SECONDS < BUILD_STOP_AT_SECONDS < BUILD_JOB_TIMEOUT_SECONDS - 120:
    raise RuntimeError('build time budget out of order: repair < stop < job timeout - 120 s')

# The owner, 2026-12-12, on his own staged builds (stage_routing plan bound; OMNI_STAGE_ROUTING=owner and his account):
# "לא מעניין אותי שנגמר הזמן... אני מעדיף שיהיה ללא הגבלת זמן, העיקר שהוא יבנה לי בסוף את מה שצריך".
# bld_00440f6f and bld_32051f17 (2026-12-10/11) were ended by BUILD_STOP_AT_SECONDS while Opus was still writing the code
# (the architecture call alone took 480 s). For those builds the 1020 s stop does not apply. What remains is not a time to
# finish, only two safeguards that end a build which is no longer working:
#   OWNER_BUILD_PROGRESS_WINDOW_SECONDS  no progress at all (no streamed line, no build event, no check round) for this long
#                                        ends the build at its next step boundary (BuildControl.checkpoint). What it does
#                                        NOT do (review of #720): a stream's ping is progress, so a stream that keeps
#                                        pinging without an answer is ended only by its own wall (3600 s) or by the
#                                        ceiling; a fully silent stream is cut by the provider idle timeout (the
#                                        catalog's timeout_seconds, 300 s), not by this window. The owner's Stop, too, is
#                                        honoured only at a step boundary: up to one model step (an hour at most)
#   OWNER_BUILD_CEILING_SECONDS          an absolute ceiling, only so a dead or looping worker's job and reservation are
#                                        released and the owner is told honestly; it is not expected to end a working build.
#                                        It is PER BUILD, counted from the build's first start across a recovery run (the
#                                        owner, 2026-12-12 evening: "2 לכל בניה"; BuildControl.owner_staged used_seconds)
#   OWNER_BUILD_REPAIR_UNTIL_SECONDS     no new repair round after this, so the best version is judged before the ceiling
#   OWNER_BUILD_JOB_TIMEOUT_SECONDS      the queue's own last resort for the owner's build jobs (build_job_timeout)
#   OWNER_STALE_BUILD_MINUTES            the janitor's age limit for the owner's RUNNING builds (maintenance.stale_builds)
#   OWNER_BUILD_HEARTBEAT_SECONDS        while a long model step streams, its progress also refreshes the build's heartbeat,
#                                        at most once in this many seconds (review of #720, A N2): without it a stream of
#                                        more than OMNI_LOST_RUNNING_MINUTES (15) left heartbeat_at old enough for
#                                        maintenance.recover_lost_running to requeue a build that was still working
# Not extended (review of #720, B should-fix 2; recorded, not changed): a deploy waits up to 20 minutes for running work
# (deploy-worker.yml, active_jobs --wait-minutes 20) and then FAILS with exit 3 without stopping anything, so a deploy
# during an owner build is refused, not one that cuts it; it is run again later. drain.sh's 1500 s deadline reaches only
# a build that started in the moment between that gate and the drain; the janitor then resumes such a build from its
# checkpoint, or ends it honestly when it has none (S4.2). Waiting 95+ minutes would hold the deploy job past its 60-minute timeout and every other release.
OWNER_BUILD_PROGRESS_WINDOW_SECONDS = 900
OWNER_BUILD_CEILING_SECONDS = 5400
OWNER_BUILD_REPAIR_UNTIL_SECONDS = OWNER_BUILD_CEILING_SECONDS - 900
OWNER_BUILD_JOB_TIMEOUT_SECONDS = OWNER_BUILD_CEILING_SECONDS + 300
OWNER_STALE_BUILD_MINUTES = OWNER_BUILD_JOB_TIMEOUT_SECONDS // 60 + 10
OWNER_BUILD_HEARTBEAT_SECONDS = 60
if not (0 < OWNER_BUILD_PROGRESS_WINDOW_SECONDS < OWNER_BUILD_REPAIR_UNTIL_SECONDS < OWNER_BUILD_CEILING_SECONDS
        < OWNER_BUILD_JOB_TIMEOUT_SECONDS - 120 and OWNER_STALE_BUILD_MINUTES * 60 > OWNER_BUILD_JOB_TIMEOUT_SECONDS
        and BUILD_STOP_AT_SECONDS < OWNER_BUILD_CEILING_SECONDS
        and 0 < OWNER_BUILD_HEARTBEAT_SECONDS < OWNER_BUILD_PROGRESS_WINDOW_SECONDS):
    raise RuntimeError("the owner's build safeguards out of order: progress window < repair < ceiling < job timeout - 120 s "
                       '< janitor age')


def build_job_timeout(account_id) -> int:
    """The queue's job timeout for a build of this account: the owner's account gets OWNER_BUILD_JOB_TIMEOUT_SECONDS (his
    staged builds may run past 1020 s); every other account keeps BUILD_JOB_TIMEOUT_SECONDS. The enqueuer (the API, the
    outbox relay, the janitor) does not see the worker's OMNI_STAGE_ROUTING, so this follows the account only; a build of
    his that is not staged still stops itself at BUILD_STOP_AT_SECONDS."""
    from .pricing import owner_account
    return OWNER_BUILD_JOB_TIMEOUT_SECONDS if owner_account(account_id) else BUILD_JOB_TIMEOUT_SECONDS


def build_job_timeout_for(pool, build_id: str) -> int:
    """build_job_timeout for a stored build, read from its request (build_requests.user_id). A build with no request row
    raises: the queue limit is never guessed."""
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT user_id FROM build_requests WHERE build_id = %s', (build_id,))
            row = cur.fetchone()
    if row is None:
        raise LookupError(f'build {build_id} has no build request: its queue timeout is unknown')
    return build_job_timeout(row[0])


def queue(redis_url: str, queue_name: str = BUILD_QUEUE, **redis_kwargs):
    from rq import Queue
    return Queue(
        queue_name,
        connection=redis_connection(redis_url, **redis_kwargs),
        default_timeout=BUILD_JOB_TIMEOUT_SECONDS,
    )

def enqueue_build(
    redis_url: str,
    func_path: str,
    *args,
    timeout: int = BUILD_JOB_TIMEOUT_SECONDS,
    job_id: str | None = None,
    queue_name: str = BUILD_QUEUE,
    **redis_kwargs,
):
    # M3: widened from a single `payload` positional to `*args` so this one
    # queue/helper can dispatch to jobs that take more than one plain
    # argument (execute_preview_launch(preview_id, project_id, version_id)),
    # not just the single-value payload M1's execute_live_build_job(build_id)
    # needed. Backward compatible: enqueue_build(url, path, build_id,
    # job_id=...) still enqueues exactly one arg, same as before.
    # M3 Rev2: optional queue_name (default unchanged) for host-scoped
    # preview cleanup -- see preview_host_queue().
    q = queue(redis_url, queue_name, **redis_kwargs)
    job = q.enqueue(
        func_path,
        *args,
        job_timeout=timeout,
        job_id=job_id,
        result_ttl=86400,
        failure_ttl=604800,
    )
    # Only after a success: a second round of timeouts on a hung Redis would be spent inside the customer's request.
    # A build or change whose enqueue failed is marked by its status poll (idle_gate.note_waiting).
    idle_gate.mark_url(redis_url)
    return job

def ping(redis_url: str, **redis_kwargs) -> bool:
    try:
        return bool(redis_connection(redis_url, **redis_kwargs).ping())
    except Exception:
        return False
