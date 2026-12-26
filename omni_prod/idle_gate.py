"""When may a maintenance loop leave the database asleep (the owner 2026-12-25: idle time should cost nothing).

Neon stops a compute after a few idle minutes; every query starts it again and it stays up for that whole stretch. The
worker host's two maintenance loops (omni_prod.maintenance, omni_prod.intake.reservation_worker maintain) swept the
database every 30 minutes each, work or no work. They recover what a crash left behind, and work only comes into being
when something is enqueued, so:

  * a successful enqueue_build, and the worker when it takes and ends a job, writes the time to one Redis key
    (`mark`); reading it does not touch the database;
  * a loop passes every tick (its own interval) while that key is younger than ACTIVE_WINDOW_SECONDS, or after a pass
    that did something or failed;
  * otherwise it passes once per OMNI_IDLE_SWEEP_SECONDS -- never zero times: work that left no mark (Redis down, or the
    API stopped before it enqueued) is picked up by that pass;
  * ticks are aligned to the wall clock, so both loops wake the database in the same stretch.

A missing key counts as activity. A key that cannot be read or parsed means the pass runs, and says so.

A failed enqueue leaves no mark. The API marks while the customer's status poll finds the build or change still QUEUED
(`note_waiting`); if nobody polls, it waits for the idle sweep.
"""
from __future__ import annotations

import logging
import os
import time

ACTIVITY_KEY = 'omni:db-activity'
IDLE_ENV = 'OMNI_IDLE_SWEEP_SECONDS'
DEFAULT_IDLE_SECONDS = 2 * 3600
# The janitor re-sends a lost queued job only while it is under 6 hours old (maintenance.queued_too_long), and an idle
# loop can go one idle period plus one tick between passes: a longer period would strand such a job.
MAX_IDLE_SECONDS = 4 * 3600
RESEND_WINDOW_SECONDS = 6 * 3600
# Longer than the longest thing a sweep watches: the owner's build is stale after queueing.OWNER_STALE_BUILD_MINUTES.
ACTIVE_WINDOW_SECONDS = 4 * 3600
NOTE_EVERY_SECONDS = 60
_LOG = logging.getLogger('omni_prod.idle_gate')


def idle_seconds(env=None) -> int:
    """OMNI_IDLE_SWEEP_SECONDS: how often an idle loop still sweeps. 0 = sweep every tick. Anything else raises."""
    env = os.environ if env is None else env
    raw = str(env.get(IDLE_ENV, '')).strip()
    if not raw:
        return DEFAULT_IDLE_SECONDS
    if not (raw.isascii() and raw.isdigit()):
        raise RuntimeError(f'{IDLE_ENV} must be a whole number of seconds (0 = sweep every tick), got {raw!r}')
    if int(raw) > MAX_IDLE_SECONDS:
        raise RuntimeError(f'{IDLE_ENV} must be at most {MAX_IDLE_SECONDS} (a lost queued job is re-sent only while '
                           f'it is under 6 hours old), got {raw}')
    return int(raw)


def mark(conn, *, clock=time.time) -> None:
    """Something that can need a sweep happened. Never fails the caller: without a mark the idle sweep still comes."""
    try:
        conn.set(ACTIVITY_KEY, int(clock()))
    except Exception as exc:                      # noqa: BLE001 - said, never raised into an enqueue
        _LOG.warning('idle gate: activity not marked (%s: %s); the idle sweep still runs', type(exc).__name__, exc)


def short_connection(redis_url: str):
    """For marking inside a customer's request: 1 s timeouts and no retry, so a hung Redis costs seconds, not tens."""
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry
    return Redis.from_url(redis_url, socket_timeout=1.0, socket_connect_timeout=1.0, retry=Retry(NoBackoff(), 0),
                          retry_on_timeout=False)


def mark_url(redis_url: str, *, connect=None, clock=time.time) -> None:
    """mark() over its own short connection. Never fails the caller."""
    try:
        conn = (connect or short_connection)(redis_url)
    except Exception as exc:                      # noqa: BLE001 - said, never raised into a request
        _LOG.warning('idle gate: activity not marked (%s: %s); the idle sweep still runs', type(exc).__name__, exc)
        return
    mark(conn, clock=clock)


_noted: dict = {}


def note_waiting(redis_url: str, *, connect=None, clock=time.time) -> None:
    """The API saw a job still waiting to start (a status poll). Mark, at most once a minute per process: a failed
    enqueue left no mark, and this one lands once Redis answers."""
    now = clock()
    if not redis_url or now - _noted.get(redis_url, float('-inf')) < NOTE_EVERY_SECONDS:
        return
    _noted[redis_url] = now
    mark_url(redis_url, connect=connect, clock=clock)


class SweepGate:
    """due() before a pass, ran() after one, wait_seconds() for the sleep between ticks."""

    def __init__(self, redis_url: str, *, tick_seconds: float, idle: int, connect=None, clock=time.time):
        self.redis_url, self.tick, self.idle, self._clock = redis_url, tick_seconds, idle, clock
        # the longest gap between passes (one idle period plus one tick), and a margin for the lost-job age, must fit
        if idle > tick_seconds and idle + tick_seconds + 600 > RESEND_WINDOW_SECONDS:
            raise RuntimeError(f'{IDLE_ENV}={idle} with a {tick_seconds} s tick could strand a lost queued job: '
                               f'together they must stay under {RESEND_WINDOW_SECONDS - 600} s')
        self._connect, self._conn = connect, None
        self._last: float | None = None
        self._busy = False

    def _redis(self):
        if self._conn is None:
            if self._connect is None:
                from .queueing import redis_connection
                self._conn = redis_connection(self.redis_url)
            else:
                self._conn = self._connect(self.redis_url)
        return self._conn

    def due(self) -> bool:
        now = self._clock()
        if self._last is None or self._busy or not self.redis_url or self.idle <= self.tick:
            return True
        if int(now // self.idle) != int(self._last // self.idle):
            return True
        try:
            raw = self._redis().get(ACTIVITY_KEY)
            if raw is None:                       # flushed or never written: unknown, so it counts as activity
                self._redis().set(ACTIVITY_KEY, int(now), nx=True)
                return True
            return now - float(raw) < ACTIVE_WINDOW_SECONDS
        except Exception as exc:                  # noqa: BLE001 - unknown is work, not idleness
            print(f'idle gate: activity unreadable ({type(exc).__name__}: {exc}); sweeping', flush=True)
            return True

    def ran(self, *, busy: bool) -> None:
        """`busy`: the pass did something or failed, so the next tick sweeps again."""
        self._last, self._busy = self._clock(), busy

    def wait_seconds(self) -> float:
        """To the next multiple of the tick on the wall clock (plus one second, so it is surely past it)."""
        if self.tick <= 0:
            return self.tick
        return self.tick - (self._clock() % self.tick) + 1
