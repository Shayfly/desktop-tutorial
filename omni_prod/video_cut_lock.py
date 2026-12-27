"""One game video is cut at a time on the whole server (E14 step 2, docs/plans/E14_BUILD_CAPACITY_PLAN_HE.md).

game_motion._CUT_LOCK is a threading.Lock: it holds back the threads of one build process, so two build processes could cut together,
and their memory added up (three loops decoded together held 978 MB, game_motion._CUT_LOCK). This lock is the kernel's (flock) on a directory all of them see. The kernel gives it up when its holder's
process ends, however it ends, so a killed build never leaves it taken and there is no stale file to clean.

The lock is a DIRECTORY opened for reading: flock needs no write permission, so the worker's unprivileged user can lock a directory
that root made. OMNI_VIDEO_CUT_LOCK_DIR names it; the worker host mounts one volume there in every service that builds
(infra/worker-host/docker-compose.yml), because a container's own directory is seen by that container alone. Unset (a developer's
machine, CI): a directory under the system's temporary one.

A lock that cannot be used means a game without video, so the deploy asks first (python -m omni_prod.video_cut_lock,
.github/workflows/deploy-worker.yml), in the new image and before the workers are drained.

What it does not cover: a cut's ffmpeg that outlives its killed parent no longer holds the lock, and nobody
stops it: it ends with the file it was reading. The memory that was measured is the decoded frames of the process itself."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import fcntl
import os
import sys
import tempfile
import time

ENV = 'OMNI_VIDEO_CUT_LOCK_DIR'
POLL_S = 0.02            # flock has no timeout of its own: a taken lock is asked for again this often
GIVE_WAY_S = 0.05        # a process that has just cut lets this much pass before its next cut, so a build that waits (it asks every
#                          POLL_S) gets its turn between two clips. Without it one build with a row of ready clips held the lock from
#                          its first clip to its last
_released = float('-inf')          # when this process last gave the lock up


class CutLockError(RuntimeError):
    """The lock itself cannot be used (its directory is missing or unreadable): no clip may be bought."""


class CutLockBusy(RuntimeError):
    """Another build was cutting for as long as this one could wait. Nothing was cut and nothing is lost: the clip is asked for again."""


def _open() -> int:
    path = (os.environ.get(ENV) or '').strip()
    try:
        if not path:
            path = os.path.join(tempfile.gettempdir(), 'omni-video-cut')
            os.makedirs(path, exist_ok=True)
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY)          # Python opens it non-inheritable: an ffmpeg started meanwhile does not hold it
    except OSError as exc:
        raise CutLockError(f'the server-wide lock for cutting videos cannot be opened at {path} ({ENV}): {exc.strerror}') from exc


def _take(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EWOULDBLOCK, errno.EACCES):
            return False
        raise CutLockError(f'the server-wide lock for cutting videos does not work here: {exc.strerror}') from exc


def ready() -> None:
    """Raises CutLockError when the lock cannot be opened or does not work here: asked before a clip is paid for. Taken by another build is fine."""
    fd = _open()
    try:
        _take(fd)
    finally:
        os.close(fd)


@contextmanager
def cutting(*, until: float, stopped=lambda: False):
    """Hold the server's cutting lock. Tried at least once, then until `until` (a time.monotonic() moment) or until `stopped()`: CutLockBusy."""
    global _released
    fd = _open()
    held = False
    try:
        time.sleep(max(0.0, min(_released + GIVE_WAY_S, until) - time.monotonic()))
        while not _take(fd):
            if stopped() or time.monotonic() >= until:
                raise CutLockBusy('another build on this server was cutting its video until ' + ('this build was stopped' if stopped() else 'the video time ended'))
            time.sleep(min(POLL_S, max(0.01, until - time.monotonic())))
        held = True
        yield
    finally:
        if held:
            _released = time.monotonic()
        os.close(fd)                 # the last descriptor of this opening: the kernel gives the lock up


def _mounted(path: str) -> bool:
    """A volume is mounted at `path`. The kernel's own list, because os.path.ismount compares devices: a volume on the same filesystem as the container's root is not a mount for it."""
    at = os.path.realpath(path)
    with open('/proc/self/mountinfo', encoding='utf-8') as rows:
        return any(row.split()[4] == at for row in rows)


def main() -> int:
    """The deploy check: the directory is a mount and the lock on it works for this user. That every service that builds mounts the SAME volume is the compose file's part (tests/test_video_cut_lock.py)."""
    path = (os.environ.get(ENV) or '').strip()
    try:
        if not path:
            raise CutLockError(f'{ENV} is not set: every container would lock a directory of its own')
        ready()
        if not _mounted(path):
            raise CutLockError(f'{path} ({ENV}) is not a mounted volume: every container would lock a directory of its own')
    except CutLockError as exc:
        print(f'::error title=video cut lock::{exc}. Games would be built without video or cut together; the old workers keep serving')
        return 1
    print(f'::notice title=video cut lock::PASS the lock at {path} works for user {os.getuid()}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
