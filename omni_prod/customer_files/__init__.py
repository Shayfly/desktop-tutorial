"""The customer's PDF and video files (owner, 2026-12-28). Design and limits: docs/design/customer-files.md.

A file's bytes and its record (`meta.json`) live in the project artifact bucket under
`customer-files/<account>/<project>/<file id>/`. No table (migration 038 holds images only). The key carries the owning
account and the project, so an id of another account or project points at nothing."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
import uuid

_LOG = logging.getLogger(__name__)
FLAG = 'OMNI_CUSTOMER_FILES'
MIB = 1024 * 1024
PART_BYTES = 3 * MIB                     # one request body; Vercel accepts 4.5 MB
MAX_UPLOAD = {'pdf': 8 * MIB, 'video': 40 * MIB}
MAX_FILES = 10                           # per project, unfinished uploads included
STALE_UPLOAD_SECONDS = 24 * 3600
LINK_MAX_BYTES = 3 * MIB // 2            # a PDF the site offers for download
LINK_MAX_FILES = 2
CARRIED_MAX_BYTES = 3 * MIB              # every file of this module in one version, together
VIDEO_OUT_MAX_BYTES = 2_300_000
MAX_PLACE = 40
MAX_TEXT = 6000
_ID = re.compile(r'cf_[0-9a-f]{32}')


class FileError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


def allowed(account_id) -> bool:
    value = (os.getenv(FLAG) or 'off').strip().lower()
    if value not in ('off', 'owner'):
        # said loudly, and off: a mistyped value must not take /api/v28/me or a build down with it
        _LOG.error("%s must be 'off' or 'owner', not %r: customer files are off", FLAG, value[:40])
        return False
    if value == 'off':
        return False
    from ..pricing import owner_account
    return owner_account(account_id)


def sniff(head: bytes) -> str | None:
    """The kind from the file's own first bytes, never its name or declared type."""
    if head.startswith(b'%PDF-'):
        return 'pdf'
    if len(head) >= 12 and head[4:8] == b'ftyp':
        return 'video'
    if head[:4] == b'\x1aE\xdf\xa3':
        raise FileError('webm_not_supported', 'WebM videos are not accepted yet; save the video as MP4', 415)
    return None


def public(meta: dict) -> dict:
    out = {k: meta.get(k) for k in ('id', 'name', 'kind', 'state', 'size', 'parts', 'created', 'info', 'use', 'place', 'skipped')}
    out['ref'] = f'148ai-file:{meta["id"]}'            # what other code binds a place to
    return out


class FileStore:
    """One account's one project. Every key it can build starts with that prefix."""

    def __init__(self, store, *, account_id: str, project_id: str):
        for part in (account_id, project_id):
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(part or '')):
                raise FileError('bad_scope', 'invalid account or project', 403)
        self.store = store
        self.prefix = f'customer-files/{account_id}/{project_id}/'

    def _key(self, file_id: str, name: str) -> str:
        if not _ID.fullmatch(str(file_id or '')):
            raise FileError('unknown_file', 'the file was not found', 404)
        return f'{self.prefix}{file_id}/{name}'

    def _keys(self, prefix: str) -> list[str]:
        out, token = [], None
        for _ in range(5):                               # at most 5000 keys: MAX_FILES files of at most 14 parts
            extra = {'ContinuationToken': token} if token else {}
            page = self.store.client.list_objects_v2(Bucket=self.store.bucket, Prefix=prefix, **extra)
            out += [o['Key'] for o in page.get('Contents') or ()]
            if not page.get('IsTruncated'):
                return out
            token = page.get('NextContinuationToken')
        raise FileError('too_many_objects', 'the file list is too long to read', 503)

    def _drop(self, key: str) -> None:
        self.store.client.delete_object(Bucket=self.store.bucket, Key=key)

    def get(self, file_id: str) -> dict:
        key = self._key(file_id, 'meta.json')
        if key not in self._keys(key):
            raise FileError('unknown_file', 'the file was not found', 404)
        return json.loads(self.store.get_bytes(key))

    def _save(self, meta: dict) -> dict:
        self.store.put_bytes(self._key(meta['id'], 'meta.json'), json.dumps(meta, ensure_ascii=False).encode())
        return meta

    def mark(self, file_id: str, reason: str) -> None:
        """Why the last build left this file out ('' when it did not): the customer reads it on the file."""
        meta = self.get(file_id)
        if (meta.get('skipped') or '') != reason:
            self._save({**meta, 'skipped': reason})

    def withdraw(self, file_ids) -> None:
        """The customer asked in words to take these off the site: their choice is cleared, the files are kept."""
        for file_id in file_ids:
            self._save({**self.get(file_id), 'use': {}})

    def _chosen_key(self, build_id: str) -> str:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(build_id or '')):
            raise FileError('bad_scope', 'invalid build', 403)
        return f'{self.prefix}chosen/{build_id}.json'

    def chosen(self, build_id: str) -> dict | None:
        """What a build froze when it started (freeze), whatever happened to the files since."""
        key = self._chosen_key(build_id)
        return json.loads(self.store.get_bytes(key)) if key in self._keys(key) else None

    def freeze(self, build_id: str, record: dict) -> None:
        """The files, places and texts one build (and every build that continues it) carries, with their bytes."""
        self.store.put_bytes(self._chosen_key(build_id), json.dumps(record, ensure_ascii=False).encode())

    def list(self) -> list[dict]:
        rows = [json.loads(self.store.get_bytes(k)) for k in self._keys(self.prefix) if k.endswith('/meta.json')]
        return sorted(rows, key=lambda m: (m['created'], m['id']))

    def start(self, *, name: str, size: int) -> dict:
        if not isinstance(size, int) or size <= 0:
            raise FileError('empty', 'the file is empty')
        if size > max(MAX_UPLOAD.values()):
            raise FileError('too_large', f'files are limited to {max(MAX_UPLOAD.values()) // MIB} MB', 413)
        now = int(time.time())
        live = []
        for meta in self.list():
            if meta['state'] == 'uploading' and now - meta['created'] > STALE_UPLOAD_SECONDS:
                self.delete(meta['id'])
            else:
                live.append(meta)
        if len(live) >= MAX_FILES:
            raise FileError('too_many', f'a project keeps at most {MAX_FILES} files; delete one first', 409)
        clean = re.sub(r'[^\w .()\-]', '', str(name or ''), flags=re.UNICODE).strip()[:80] or 'file'
        return self._save({'id': f'cf_{uuid.uuid4().hex}', 'name': clean, 'kind': None, 'state': 'uploading',
                           'size': size, 'parts': math.ceil(size / PART_BYTES), 'created': now, 'info': {},
                           'use': {}, 'place': '', 'text': ''})

    def put_part(self, file_id: str, number: int, data: bytes) -> dict:
        meta = self.get(file_id)
        if meta['state'] != 'uploading':
            raise FileError('already_complete', 'this file was already uploaded', 409)
        if not 0 <= number < meta['parts']:
            raise FileError('bad_part', 'no such part')
        expected = PART_BYTES if number < meta['parts'] - 1 else meta['size'] - PART_BYTES * (meta['parts'] - 1)
        if len(data) != expected:
            raise FileError('bad_part', f'part {number} has {len(data)} bytes, not {expected}')
        if number == 0:
            try:
                kind = sniff(data[:16])                    # refused at the first part, not after 40 MB
                if kind is None:
                    raise FileError('unsupported_type', 'only PDF, MP4 and MOV files are accepted', 415)
                if meta['size'] > MAX_UPLOAD[kind]:
                    raise FileError('too_large', f'{kind} files are limited to {MAX_UPLOAD[kind] // MIB} MB', 413)
            except FileError:
                self.delete(file_id)                       # nothing of a refused file is kept
                raise
        self.store.put_bytes(self._key(file_id, f'part-{number:03d}'), data)
        return {'id': file_id, 'part': number}

    def complete(self, file_id: str) -> dict:
        meta = self.get(file_id)
        if meta['state'] == 'ready':
            return meta
        have = set(self._keys(self._key(file_id, 'part-')))
        want = [self._key(file_id, f'part-{n:03d}') for n in range(meta['parts'])]
        missing = [k for k in want if k not in have]
        if missing:
            raise FileError('incomplete', f'{len(missing)} parts of the file did not arrive', 409)
        data = b''.join(self.store.get_bytes(k) for k in want)
        try:
            kind = sniff(data[:16])
            if len(data) != meta['size'] or kind is None:
                raise FileError('unsupported_type', 'only PDF, MP4 and MOV files are accepted', 415)
            if len(data) > MAX_UPLOAD[kind]:
                raise FileError('too_large', f'{kind} files are limited to {MAX_UPLOAD[kind] // MIB} MB', 413)
            if kind == 'pdf':
                from .pdf import clean
                data, info = clean(data)
            else:
                from .video import scrub
                data, info = scrub(data)
        except FileError as exc:
            if exc.status < 500:                           # refused: not kept. This host failing is not the file's
                self.delete(file_id)
            raise
        if self._key(file_id, 'meta.json') not in self._keys(self._key(file_id, 'meta.json')):
            raise FileError('unknown_file', 'the upload was cancelled', 404)      # deleted while it was checked
        stored = self.store.put_bytes(self._key(file_id, 'data'), data)
        for k in want:
            self._drop(k)
        text = info.pop('text', '')
        meta.update(kind=kind, state='ready', size=len(data), info=info, text=text,
                    sha256=hashlib.sha256(data).hexdigest())
        if getattr(stored, 'sha256', meta['sha256']) != meta['sha256']:
            raise FileError('integrity', 'storage digest mismatch', 502)
        return self._save(meta)

    def read(self, meta: dict) -> bytes:
        data = self.store.get_bytes(self._key(meta['id'], 'data'))
        if hashlib.sha256(data).hexdigest() != meta.get('sha256'):
            raise FileError('integrity', 'the stored file does not match its checksum', 502)
        return data

    def approve(self, file_id: str, *, link: bool, text: str, show: bool, place: str) -> dict:
        """The customer's decision: what of this file goes into the site, and where."""
        meta = self.get(file_id)
        if meta['state'] != 'ready':
            raise FileError('incomplete', 'the file is still uploading', 409)
        text = '\n'.join(line.strip() for line in str(text or '').replace('\r', '').split('\n') if line.strip())
        use = {}
        if meta['kind'] == 'pdf':
            if link:
                if meta['size'] > LINK_MAX_BYTES:
                    raise FileError('link_too_large', 'for a download link the PDF must be under 1.5 MB', 413)
                others = [m for m in self.list() if m['id'] != file_id and (m.get('use') or {}).get('link')]
                if len(others) >= LINK_MAX_FILES:
                    raise FileError('too_many_links', f'a site offers at most {LINK_MAX_FILES} PDF downloads', 409)
                use['link'] = True
            if text:
                if not meta['info'].get('has_text'):
                    raise FileError('no_text', 'this PDF has no text that can be read')
                if len(text) > MAX_TEXT:
                    raise FileError('text_too_long', f'at most {MAX_TEXT} characters')
                use['read'] = text
        elif show:
            for other in self.list():                      # one video in a site: the last one chosen
                if other['id'] != file_id and (other.get('use') or {}).get('show'):
                    self._save({**other, 'use': {}})
            use['show'] = True
        meta['use'] = use
        meta['place'] = re.sub(r'[^\w \-]', '', str(place or ''), flags=re.UNICODE).strip()[:MAX_PLACE]
        return self._save(meta)

    def delete(self, file_id: str) -> dict:
        keys = self._keys(self._key(file_id, ''))
        if not keys:
            raise FileError('unknown_file', 'the file was not found', 404)
        for key in sorted(keys, key=lambda k: k.endswith('/meta.json')):    # the record last: a failed delete can be retried
            self._drop(key)
        return {'id': file_id, 'deleted': True}
