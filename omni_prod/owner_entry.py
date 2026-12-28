"""The owner's button into his own product: one-time ticket, API side and preview-host side (the owner, 2026-12-28).

The API (POST /api/v28/projects/{p}/previews/{id}/owner-entry) makes a random ticket, sends ONLY its sha256 and expiry to
the preview host, and answers the ticket to the signed-in owner, whose browser posts it to the product's /owner/claim. The
preview host writes the file the product's owner_access.py reads (the fixed contract):

    DATA_DIR/owner-access/tickets/<sha256 hex of the ticket>.json   {"v":1,"expires":<unix seconds>}

The ticket itself is never stored, never logged and never in an address: the queue holds its hash.

The data folder belongs to the product (uid 65534), so its content is hostile: every step below is relative to an open
directory handle, follows no symbolic link, and the file is renamed into place. `tickets` is made root's, 0755, so the
running product cannot change a ticket in it. That is NOT a barrier against the product: `owner-access` is the product's
(its access.db lives in it), so it can rename `tickets` aside, make its own and put a ticket there. It gains nothing it
does not have -- it can write access.db itself. A hostile product is inside its own administrator's trust boundary; what
this writer protects is the host, which writes as root into a folder the product controls.

A worker image without this module (rolled back or older) fails the job; no worker in time leaves it queued. Both are
answered to the owner as an error, never as success: the API waits for the job a bounded time.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import time

from .preview_runtime import PREVIEW_UID, container_name, project_data_dir
from .queueing import enqueue_build, preview_host_queue

TASK = 'omni_prod.owner_entry.write_ticket_task'
MAX_TTL_SECONDS = 900          # the contract's ceiling; the product refuses an expiry further ahead
TICKET_TTL_SECONDS = 600       # under the ceiling, so a clock a little behind on the host does not refuse a fresh ticket
WAIT_SECONDS = 8.0             # how long the API waits for the preview host
POLL_SECONDS = 0.2
CLAIM_PATH = '/owner/claim'
_DIGEST = re.compile(r'^[0-9a-f]{64}$')
_TICKET_FILE = re.compile(r'^[0-9a-f]{64}\.json$')
CLEANUP_MAX_REMOVED = 50
CLEANUP_MAX_LOOKED = 2000

# What the owner reads when the button cannot work, by error code, in the three languages of the workspace.
MESSAGES = {
    'owner_access_off': {
        'he': 'כניסה כמנהל האתר לא פתוחה בחשבון הזה.',
        'en': 'Signing in as the site administrator is not open on this account.',
        'ar': 'الدخول كمدير الموقع غير متاح في هذا الحساب.'},
    'preview_not_running': {
        'he': 'התצוגה של האתר לא פועלת כרגע. הפעל אותה ולחץ שוב.',
        'en': 'The site preview is not running. Start it and press again.',
        'ar': 'معاينة الموقع لا تعمل الآن. شغّلها ثم اضغط مرة أخرى.'},
    'owner_access_not_in_version': {
        'he': 'בגרסה הזאת של האתר עדיין אין כניסת מנהל.',
        'en': 'This version of the site has no administrator sign-in yet.',
        'ar': 'لا يوجد دخول للمدير في هذا الإصدار من الموقع بعد.'},
    'owner_access_no_data': {
        'he': 'התצוגה הזאת לא שומרת נתונים, ולכן אי אפשר להיכנס כמנהל. הפעל תצוגה חדשה.',
        'en': 'This preview keeps no data, so there is no administrator to sign in. Start a new preview.',
        'ar': 'هذه المعاينة لا تحفظ البيانات، لذلك لا يمكن الدخول كمدير. شغّل معاينة جديدة.'},
    'owner_access_busy': {
        'he': 'שרת התצוגות לא ענה בזמן. נסה שוב בעוד דקה.',
        'en': 'The preview server did not answer in time. Try again in a minute.',
        'ar': 'لم يردّ خادم المعاينة في الوقت المحدد. حاول مرة أخرى بعد دقيقة.'},
    'owner_access_failed': {
        'he': 'לא הצלחנו להכין כניסה לאתר הזה. נסה שוב; אם זה חוזר, הפעל תצוגה חדשה.',
        'en': 'We could not prepare a sign-in for this site. Try again; if it repeats, start a new preview.',
        'ar': 'تعذّر تجهيز الدخول إلى هذا الموقع. حاول مرة أخرى؛ وإذا تكرر ذلك فشغّل معاينة جديدة.'},
}


class OwnerEntryError(Exception):
    def __init__(self, code: str, status: int = 503) -> None:
        super().__init__(code)
        self.code, self.status = code, status
        self.detail = {'error': code, 'messages': MESSAGES[code]}


# ------------------------------------------------------------------------------------------------ API side
def request_ticket(redis_url: str, preview_id: str, host: str, *, wait_seconds: float = WAIT_SECONDS) -> str:
    """A new ticket, once the preview host has written its file. Raises OwnerEntryError: never a ticket without a file."""
    ticket = secrets.token_urlsafe(32)
    digest = hashlib.sha256(ticket.encode('utf-8')).hexdigest()
    try:
        job = enqueue_build(redis_url, TASK, preview_id, digest, int(time.time()) + TICKET_TTL_SECONDS,
                            queue_name=preview_host_queue(host), job_id=f'owner-entry-{digest[:32]}', timeout=30)
        deadline = time.monotonic() + wait_seconds
        while True:
            status = job.get_status(refresh=True)
            if status == 'finished':
                return ticket
            if status in ('failed', 'stopped', 'canceled'):
                raise OwnerEntryError('owner_access_failed')
            if time.monotonic() >= deadline:
                job.delete()                       # not run later for a ticket nobody received
                raise OwnerEntryError('owner_access_busy')
            time.sleep(POLL_SECONDS)
    except OwnerEntryError:
        raise
    except Exception as exc:                       # the queue itself could not be reached
        raise OwnerEntryError('owner_access_busy') from exc


# ------------------------------------------------------------------------------------------- preview-host side
def _folder(parent: int, name: str, *, mode: int, owner: int, take_over: bool) -> int:
    """An open handle on the folder `name` under the open folder `parent`; a symbolic link or a file there raises.
    A folder made here gets `owner` and `mode`; with take_over an existing one does too."""
    made = True
    try:
        os.mkdir(name, mode, dir_fd=parent)
    except FileExistsError:
        made = False
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    if made or take_over:
        if os.geteuid() == 0:                      # the preview worker is root; a test run without root keeps its own user
            os.fchown(fd, owner, owner)
        os.fchmod(fd, mode)
    return fd


def _expired(folder: int, name: str, now: int) -> bool:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 256:
            return False
        data = json.loads(os.read(fd, 257))
    finally:
        os.close(fd)
    expires = data.get('expires') if isinstance(data, dict) else None
    return type(expires) is int and expires < now


def _remove_expired(folder: int, keep: str, now: int) -> int:
    removed = 0
    with os.scandir(folder) as entries:
        for looked, entry in enumerate(entries):
            if looked >= CLEANUP_MAX_LOOKED or removed >= CLEANUP_MAX_REMOVED:
                break
            if entry.name == keep or not _TICKET_FILE.match(entry.name):
                continue
            try:
                if _expired(folder, entry.name, now):
                    os.unlink(entry.name, dir_fd=folder)
                    removed += 1
            except (OSError, ValueError, RecursionError):
                continue                           # what the product left there is not a reason to refuse the owner
    return removed


def write_ticket(data_dir: str, digest: str, expires: int, *, now: int | None = None) -> None:
    """Write data_dir/owner-access/tickets/<digest>.json: atomic, 0644, root's, following no link."""
    now = int(time.time()) if now is None else now
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise ValueError('owner ticket: the hash is not 64 hex characters')
    if type(expires) is not int or not now < expires <= now + MAX_TTL_SECONDS:
        raise ValueError(f'owner ticket: the expiry must be 1 to {MAX_TTL_SECONDS} seconds ahead')
    handles = [os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    try:
        handles.append(_folder(handles[-1], 'owner-access', mode=0o700, owner=PREVIEW_UID, take_over=False))
        handles.append(_folder(handles[-1], 'tickets', mode=0o755, owner=0, take_over=True))
        tickets = handles[-1]
        name, temporary = f'{digest}.json', f'.{secrets.token_hex(16)}.tmp'
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=tickets)
        try:
            try:
                os.write(fd, json.dumps({'v': 1, 'expires': expires}, separators=(',', ':')).encode())
                os.fchmod(fd, 0o644)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.rename(temporary, name, src_dir_fd=tickets, dst_dir_fd=tickets)   # replaces a link, never follows it
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=tickets)
            except FileNotFoundError:
                pass
            raise
        _remove_expired(tickets, name, now)
    finally:
        for handle in reversed(handles):
            os.close(handle)


def _write_for_preview(preview_id: str, digest: str, expires: int, *, repo, data_root: str, this_host: str) -> None:
    container_name(preview_id)                     # raises on an id that is not a preview's
    target = repo.owner_entry_target(preview_id)
    if target is None or target['status'] != 'RUNNING' or target['runtime_host'] != this_host:
        raise RuntimeError(f'owner ticket: preview {preview_id} is not running on this host')
    if target['data_storage'] != 'persistent' or not data_root:
        raise RuntimeError(f'owner ticket: preview {preview_id} has no data folder')
    write_ticket(project_data_dir(data_root, target['project_id']), digest, expires)


def write_ticket_task(preview_id: str, digest: str, expires: int) -> None:
    """The job of the preview host's own queue (omni-preview-host-<host>)."""
    from .db import DatabasePool
    from .preview_jobs import preview_runtime_host
    from .preview_repository import PostgresPreviewRepository
    pool = DatabasePool(os.environ['OMNI_DATABASE_URL'])
    try:
        _write_for_preview(preview_id, digest, expires, repo=PostgresPreviewRepository(pool),
                           data_root=os.getenv('OMNI_PREVIEW_DATA_ROOT', '').strip(), this_host=preview_runtime_host())
    finally:
        pool.close()
