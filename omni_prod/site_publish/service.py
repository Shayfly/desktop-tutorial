"""Publish and unpublish (spec section 5.4). Every call returns an Outcome: a failure is never an exception the route can
turn into a success, and every failure carries the customer's sentence with its action.

The order of publish:
 1. the version belongs to the project and was accepted (`approved`); its files hash to the checksum the workspace holds;
 2. the snapshot is built from THOSE files (not from the newest version) and the checks run on its bytes;
 3. the name is claimed (the unique index decides), the release row is written (idempotent on the caller's key);
 4. the files and the manifest are stored under their hashes and read back, hash by hash;
 5. ONE transaction switches the live pointer, asserting the pointer it read;
 6. the public address is fetched like a visitor and the bytes compared with the manifest; a mismatch puts the pointer back.
A failure before 5 never touches the pointer; a failure at 6 restores the previous release. What was live before stays live."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from .. import secret_scan
from . import live as live_check
from . import names, snapshot
from .config import SitesConfig
from .store import CONFLICT, OK, SUSPENDED, NameTaken
from .words import INELIGIBLE, both, say


@dataclass
class Outcome:
    ok: bool
    status: int
    code: str
    site: dict | None = None
    release_id: str | None = None
    address: str | None = None
    problems: list = field(default_factory=list)
    suggestion: str | None = None
    what: str = ''                  # the file, reference or number the sentence names (words.WORDS[code] `{what}`)
    evidence: dict = field(default_factory=dict)

    def body(self) -> dict:
        out = {'ok': self.ok, 'code': self.code, **both(self.code, self.what)}
        if self.address:
            out['address'] = self.address
        if self.release_id:
            out['release_id'] = self.release_id
        if self.problems:
            out['problems'] = self.problems
        if self.suggestion:
            out['suggestion'] = self.suggestion
        if self.site:
            out['site'] = self.site
        return out


def view(site, address: str | None) -> dict:
    return {'id': site.id, 'name': site.name, 'state': site.state,
            'address': address if site.state == 'published' else None, 'address_kept': address}


def _ineligible(why: snapshot.Ineligible, release_id: str | None = None) -> Outcome:
    """A page that cannot be a document: the sentence of ITS code, naming the file or reference at fault."""
    return Outcome(False, 422, why.code, release_id=release_id, what=why.what, evidence={'ineligible': why.code})


def _fail(site_was_live: bool, release_id: str | None = None, *, status: int = 502) -> Outcome:
    return Outcome(False, status, "failed_site_kept" if site_was_live else "failed_nothing_live", release_id=release_id)


def _gates(snap: snapshot.Snapshot) -> tuple[list, list]:
    """(the gate records, the customer's problems). Every check runs on the bytes that will be served."""
    findings = []
    for path, data in sorted(snap.files.items()):
        for f in secret_scan.scan_text(data.decode('utf-8'), path=snapshot.ROOT + path.lstrip('/')):
            findings.append({'kind': f.kind, 'path': f.path})        # never the line: it holds the secret
    gate = {'name': 'secrets', 'result': 'fail' if findings else 'pass', 'snapshot_sha256': snap.manifest_sha256,
            'findings': findings}
    return [gate], ([say('secrets')] if findings else [])


def publish(*, store, objects, config: SitesConfig, workspace, approved, account_id: str, project_id: str,
            owner_project_id: str, version_id: str, name: str | None, idempotency_key: str | None = None, fetch=None,
            actor: str | None = None) -> Outcome:
    actor = actor or account_id
    fetch = fetch or live_check.fetch_https                         # looked up at call time: the one real fetcher
    key = (idempotency_key or '').strip() or f'auto-{uuid.uuid4().hex}'
    if len(key) > 200:
        return Outcome(False, 422, 'request_invalid')
    # 1. the approved version, byte for byte
    try:
        version = workspace.get(project_id=project_id, version_id=version_id)
    except KeyError:
        return Outcome(False, 404, 'not_approved')
    if not approved(project_id, version_id):
        return Outcome(False, 409, 'not_approved')
    repository = version.repository()
    from ..workspace import _checksum
    if _checksum(repository) != version.checksum:
        return Outcome(False, 500, 'failed_nothing_live', evidence={'integrity': 'version bytes differ from its checksum'})
    # 2. the snapshot of those files
    problems, gates, snap, why = [], [], None, None
    try:
        snap = snapshot.build(repository, version_id=version.id, repository_sha256=version.checksum)
        gates, problems = _gates(snap)
    except snapshot.Ineligible as exc:
        why = exc
    site = store.site_for_project(project_id)
    if site is not None and site.account_id != account_id:
        return Outcome(False, 404, 'not_live')                       # never another account's site
    if site is None and why is not None:
        return _ineligible(why)
    # 3. the name, the release row
    if site is None:
        if not name:
            return Outcome(False, 422, 'name_required')
        reserved = store.reserved_rows()
        try:
            clean = names.check(name, reserved)
        except names.NameRefused as exc:
            return Outcome(False, 422, 'name_reserved' if exc.code == 'reserved' else 'name_not_allowed')
        try:
            site, _ = store.claim_site(project_id=project_id, owner_project_id=owner_project_id, account_id=account_id,
                                       name=clean)
        except NameTaken:
            free = store.closest_free_name(clean, reserved)
            return Outcome(False, 409, 'name_taken' if free else 'name_taken_none', suggestion=free)
    elif name and names.normalize(name) != site.name:
        return Outcome(False, 409, 'name_locked')
    address = config.address(site.name)
    if site.state == 'suspended':
        return Outcome(False, 403, 'suspended')
    if site.state == 'published' and site.live_release_id:
        current = store.release(site.live_release_id)
        if current is not None and current.version_id == version_id and current.status == 'LIVE':
            return Outcome(True, 200, 'published', view(site, address), current.id, address)   # already live: nothing to redo
    release, created = store.create_release(site_id=site.id, version_id=version_id, repository_sha256=version.checksum,
                                            requested_by=actor, idempotency_key=key)
    if not created:
        return _replay(site, release, address)
    was_live = site.live_release_id is not None
    if why is not None or problems:
        reason = why.code if why is not None else 'secrets'
        if why is not None:                     # the file at fault is kept in the release's gates: a replay names it too
            gates = [{'name': 'eligibility', 'result': 'fail', 'code': why.code, 'what': why.what}]
        store.finish_failed(release.id, status='REJECTED', reason=reason, gates=gates or None, event='publish_rejected',
                            actor=actor, detail={'detail': why.detail if why is not None else ''})
        if why is not None:
            return _ineligible(why, release.id)
        return Outcome(False, 422, 'not_ready', release_id=release.id, problems=problems)
    # 4. the bytes into the store, by hash, read back
    try:
        for path, data in snap.files.items():
            digest = snapshot.sha256(data)
            objects.put_bytes(snapshot.object_key(digest), data)
            if snapshot.sha256(objects.get_bytes(snapshot.object_key(digest))) != digest:
                raise RuntimeError(f'read-back differs for {path}')
        mkey = snapshot.manifest_key(snap.manifest_sha256)
        objects.put_bytes(mkey, snap.manifest_bytes)
        if snapshot.sha256(objects.get_bytes(mkey)) != snap.manifest_sha256:
            raise RuntimeError('read-back differs for the manifest')
        store.mark_ready(release.id, manifest_key=mkey, manifest_sha256=snap.manifest_sha256, gates=gates)
    except Exception as exc:
        store.finish_failed(release.id, status='FAILED', reason='store_unavailable', gates=gates, event='publish_failed',
                            actor=actor, detail={'error': type(exc).__name__})
        return _fail(was_live, release.id)
    # 5. the one switch
    prior_state = site.state
    previous = site.live_release_id
    try:
        switched = store.switch_live(site.id, release.id, expected_previous=previous, actor=actor)
    except Exception as exc:
        store.finish_failed(release.id, status='FAILED', reason='switch_failed', gates=gates, event='publish_failed',
                            actor=actor, detail={'error': type(exc).__name__})
        return _fail(was_live, release.id)
    if switched != OK:
        store.finish_failed(release.id, status='FAILED', reason='concurrent_publish' if switched == CONFLICT else 'suspended',
                            gates=gates, event='publish_failed', actor=actor)
        return Outcome(False, 409 if switched == CONFLICT else 403, 'busy' if switched == CONFLICT else 'suspended')
    # 6. read the address back from outside
    try:
        result = live_check.check(snap.manifest, address, fetch, release_id=release.id)
    except Exception as exc:
        result = {'ok': False, 'reason': 'check_crashed', 'detail': type(exc).__name__, 'address': address}
    if not result.get('ok'):
        store.revert_live(site.id, release.id, previous=previous, prior_state=prior_state,
                          reason=f"live_check_{result.get('reason', 'failed')}", live_check=result, actor=actor)
        return _fail(was_live, release.id)
    try:
        store.mark_live(release.id, result)
    except Exception:
        store.revert_live(site.id, release.id, previous=previous, prior_state=prior_state, reason='mark_live_failed',
                          live_check=result, actor=actor)
        return _fail(was_live, release.id)
    site = store.site_for_project(project_id)
    return Outcome(True, 200, 'published', view(site, address), release.id, address,
                   evidence={'manifest_sha256': snap.manifest_sha256, 'repository_sha256': version.checksum,
                             'live_check': {'ok': True, 'checked': result['checked']}})


def _replay(site, release, address) -> Outcome:
    """The same request again: the same answer, no second release, no second snapshot, no second event."""
    if release.status == 'LIVE' and site.live_release_id == release.id:
        return Outcome(True, 200, 'published', view(site, address), release.id, address)
    if release.status in ('REJECTED', 'FAILED'):
        if release.reason == 'secrets':
            return Outcome(False, 422, 'not_ready', release_id=release.id, problems=[say('secrets')])
        if release.status == 'REJECTED' and release.reason in INELIGIBLE:
            gate = next((g for g in release.gates or [] if g.get('name') == 'eligibility'), {})
            return Outcome(False, 422, release.reason, release_id=release.id, what=gate.get('what', ''),
                           evidence={'ineligible': release.reason})
        return _fail(site.live_release_id is not None, release.id)
    return Outcome(False, 409, 'busy', release_id=release.id)


def unpublish(*, store, config: SitesConfig, account_id: str, project_id: str, actor: str | None = None) -> Outcome:
    site = store.site_for_project(project_id)
    if site is None or site.account_id != account_id:
        return Outcome(True, 200, 'not_live')
    address = config.address(site.name)
    result = store.unpublish(site.id, actor=actor or account_id)
    if result == SUSPENDED:
        return Outcome(False, 403, 'suspended')
    site = store.site_for_project(project_id)
    return Outcome(True, 200, 'unpublished' if result == OK else 'not_live', view(site, address), address=address)


def state(*, store, config: SitesConfig, account_id: str, project_id: str) -> dict:
    site = store.site_for_project(project_id)
    if site is None or site.account_id != account_id:
        return {'state': 'draft', 'address': None}
    return view(site, config.address(site.name))
