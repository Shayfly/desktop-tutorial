"""One game video is cut at a time on the whole server (E14 step 2, docs/plans/E14_BUILD_CAPACITY_PLAN_HE.md).

game_motion._CUT_LOCK is a threading.Lock: it holds back the threads of one build process, so two build processes could cut together,
at up to 978 MB each. This lock is the kernel's (flock) on a directory all of them see. The kernel gives it up when its holder's
process ends, however it ends, so a killed build never leaves it taken and there is no stale file to clean.

The lock is a DIRECTORY opened for reading: flock needs no write permission, so the worker's unprivileged user can lock a directory
that root made. OMNI_VIDEO_CUT_LOCK_DIR names it; the worker host mounts one volume there in every service that builds
(infra/worker-host/docker-compose.yml), because a container's own directory is seen by that container alone. Unset (a developer's
machine, CI): a directory under the system's temporary one.

What it does not cover: a cut's ffmpeg that outlives its killed parent (at most game_motion.DECODE_TIMEOUT_S of work) no longer
holds the lock. The memory that was measured is the decoded frames of the process itself."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import fcntl
import os
import tempfile
import time

ENV = 'OMNI_VIDEO_CUT_LOCK_DIR'
POLL_S = 0.25            # flock has no timeout of its own: a taken lock is asked for again this often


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
    """Raises CutLockError when the lock cannot be opened: asked before a clip is paid for."""
    os.close(_open())


@contextmanager
def cutting(*, until: float, stopped=lambda: False):
    """Hold the server's cutting lock. Tried at least once, then until `until` (a time.monotonic() moment) or until `stopped()`: CutLockBusy."""
    fd = _open()
    try:
        while not _take(fd):
            if stopped() or time.monotonic() >= until:
                raise CutLockBusy('another build on this server was cutting its video until ' + ('this build was stopped' if stopped() else 'the video time ended'))
            time.sleep(min(POLL_S, max(0.01, until - time.monotonic())))
        yield
    finally:
        os.close(fd)                 # the last descriptor of this opening: the kernel gives the lock up
