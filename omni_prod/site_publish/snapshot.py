"""The snapshot: the approved version's served files, each named by the hash of its bytes (spec section 3.1, 5.6).

Tier A is the content route's site (omni_prod/site_content): its page is `public/index.html`, served by a fixed GET-only
app at `/` and `/index.html`. The snapshot is the bytes of the files under `public/`, nothing else: no `app.py`, no tests,
no `.omni/`. The bytes are the UTF-8 of the repository's own text, so the hash of a served file is the hash of the file
in the approved version (the same bytes the version's checksum covers).

A version is eligible only if the page cannot need a program behind it (spec 3.1, criteria 3 and 4, read from the files
because no program is started in this slice): the content route's marker is present, there is a page, nothing posts or
sends data to the site's own address, every local reference resolves inside the snapshot, and the bounds hold. Every
refusal is an `Ineligible` with a code; none is a default.

Bounds (every loop has a limit; a breach refuses, loudly): MAX_FILES and MAX_BYTES are ESTIMATES taken from the spec,
to be calibrated on real builds (the largest page seen so far carried a 1.7 MB inline image)."""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from ..repository_assets import CUSTOMER_FILE, AssetCarryError, decode

ROOT = 'public/'
MARKER = 'content/site.json'
INDEX = '/index.html'
MAX_FILES = 100
MAX_BYTES = 10 * 1024 * 1024
SCHEMA = '148ai.site_manifest/1'
TYPES = {
    '.html': 'text/html; charset=utf-8', '.htm': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.txt': 'text/plain; charset=utf-8',
    '.xml': 'application/xml; charset=utf-8', '.webmanifest': 'application/manifest+json; charset=utf-8',
}
# the served types, with those only a customer's own file may have (a public/ file of them is still refused)
CONTENT_TYPES = {**TYPES, '.pdf': 'application/pdf', '.mp4': 'video/mp4', '.jpg': 'image/jpeg'}
_EXTERNAL = re.compile(r'^(?:https?:)?//|^(?:mailto|tel|sms|whatsapp|data|geo):', re.I)
_PROGRAM = re.compile(r'\b(?:XMLHttpRequest|sendBeacon|WebSocket|EventSource)\b|\bfetch\s*\(', re.I)


class Ineligible(ValueError):
    """This version cannot be published as a document. `code` says why; `detail` is for the evidence; `what` is the file, the
    reference or the number the customer's sentence names (words.WORDS[code] has a `{what}` where it needs one)."""

    def __init__(self, code: str, detail: str = '', what: str = ''):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code, self.detail, self.what = code, detail, what


@dataclass(frozen=True)
class Snapshot:
    files: dict               # served path ('/index.html') -> bytes
    manifest: dict
    manifest_bytes: bytes
    manifest_sha256: str


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def object_key(digest: str) -> str:
    return f'sites/files/{digest}'


def manifest_key(digest: str) -> str:
    return f'sites/manifests/{digest}.json'


def canonical(manifest: dict) -> bytes:
    return json.dumps(manifest, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


class _Refs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs: list[tuple[str, str]] = []       # (tag, value) of every reference that names a file
        self.forms: list[dict] = []
        self.scripts: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or '') for k, v in attrs}
        if tag == 'form':
            self.forms.append(a)
        elif tag in ('a', 'link', 'area') and 'href' in a:
            self.refs.append((tag, a['href']))
        elif tag in ('script', 'img', 'source', 'iframe', 'video', 'audio', 'embed', 'track', 'input') and 'src' in a:
            self.refs.append((tag, a['src']))
        if tag == 'script':
            self._in_script = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)


def _local_target(page_path: str, value: str) -> str | None:
    """The served path a reference names, or None when it names nothing of ours (an anchor, an external address)."""
    v = value.strip()
    if not v or v.startswith('#') or _EXTERNAL.match(v) or v.lower().startswith('javascript:'):
        return None
    parts = urlsplit(v)
    path = unquote(parts.path)
    if not path:
        return None
    base = path if path.startswith('/') else posixpath.join(posixpath.dirname(page_path), path)
    norm = posixpath.normpath(base)
    if path.endswith('/') or norm == '/':
        norm = posixpath.join(norm, 'index.html')
    return norm


def _check_html(page_path: str, text: str, served: set[str]) -> None:
    p = _Refs()
    try:
        p.feed(text)
        p.close()
    except Exception as exc:                        # the parser does not raise on bad HTML; anything else is not ours
        raise Ineligible('unreadable_page', f'{page_path}: {type(exc).__name__}', page_path) from exc
    for form in p.forms:
        action = (form.get('action') or '').strip()
        if action.lower().startswith('https://'):
            continue                                # a form to another https address does not touch ours
        raise Ineligible('form_to_own_address', page_path, page_path)
    for chunk in p.scripts:
        if _PROGRAM.search(chunk):
            raise Ineligible('page_sends_data', page_path, page_path)
    for tag, value in p.refs:
        target = _local_target(page_path, value)
        if target is not None and target not in served:
            raise Ineligible('dangling_reference', f'{page_path} -> {target}', target)


def build(repository: dict, *, version_id: str, repository_sha256: str) -> Snapshot:
    """The snapshot of an approved version's repository, or Ineligible."""
    if MARKER not in repository:
        raise Ineligible('not_a_content_site', f'{MARKER} is missing')
    files: dict[str, bytes] = {}
    for path in sorted(repository):
        if not path.startswith(ROOT):
            continue
        rel = path[len(ROOT):]
        if not rel or rel.startswith('.') or '/.' in rel or '..' in rel.split('/'):
            raise Ineligible('unsafe_path', path, '/' + rel)
        suffix = posixpath.splitext(rel)[1].lower()
        if suffix not in TYPES:
            raise Ineligible('unserved_file_type', path, '/' + rel)
        content = repository[path]
        if not isinstance(content, str):
            raise Ineligible('unreadable_page', path, '/' + rel)
        files['/' + rel] = content.encode('utf-8')
        if len(files) > MAX_FILES:
            raise Ineligible('too_many_files', str(MAX_FILES), str(MAX_FILES))
    for path in sorted(repository):            # the customer's PDF, video and poster live beside public/, as their real bytes
        if CUSTOMER_FILE.fullmatch(path):
            try:
                files['/' + path] = decode(path, repository[path])
            except AssetCarryError as exc:
                raise Ineligible('unreadable_page', path, '/' + path) from exc
    if INDEX not in files:
        raise Ineligible('no_page', ROOT + 'index.html')
    if sum(len(b) for b in files.values()) > MAX_BYTES:
        raise Ineligible('too_large', str(MAX_BYTES), str(MAX_BYTES // (1024 * 1024)))
    served = set(files)
    for path, data in files.items():
        suffix = posixpath.splitext(path)[1].lower()
        if suffix in ('.html', '.htm'):
            _check_html(path, data.decode('utf-8'), served)
        elif suffix in ('.js', '.mjs') and _PROGRAM.search(data.decode('utf-8')):
            raise Ineligible('page_sends_data', path, path)
    manifest = {
        'schema': SCHEMA, 'version_id': version_id, 'repository_sha256': repository_sha256,
        'files': [{'path': p, 'sha256': sha256(b), 'size': len(b), 'content_type': CONTENT_TYPES[posixpath.splitext(p)[1].lower()]}
                  for p, b in sorted(files.items())],
    }
    raw = canonical(manifest)
    return Snapshot(files=files, manifest=manifest, manifest_bytes=raw, manifest_sha256=sha256(raw))
