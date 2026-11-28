"""Warehouse 131 (publish to a real address), on REAL PostgreSQL: the four acceptance conditions of WAREHOUSE.md item 131.

 1. after the customer's approval the address answers 200 (read back from outside by the live check, and by the public app);
 2. the bytes served are the approved version's files: the hash of each served file equals the hash in the approved version;
 3. a failed publish is loud (never a 2xx, a sentence with an action) and the address that was live keeps answering;
 4. unpublish works: the address answers 404, the name stays, publishing again returns at the same address.

Real: migration 050, the real store, the real service, the real serve() (what the public app answers), the real workspace
and a REAL content-route repository (the owner's law-firm production row). Doubles: the object store (one external
boundary, `Bucket`), and the network between the check and the public app (`Outside` calls the real serve()). Skipped,
reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL, migrated with python -m omni_prod.migrate, 050 included)."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid

import pytest

DATABASE_URL = os.environ.get('M4D2_DATABASE_URL', '')


def _skip_reason():
    if not DATABASE_URL:
        return 'needs PostgreSQL (M4D2_DATABASE_URL), migrated with python -m omni_prod.migrate'
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            have = conn.execute("SELECT to_regclass('public.published_sites')").fetchone()[0]
    except Exception as exc:
        return f'no live Postgres at M4D2_DATABASE_URL: {exc}'
    return None if have else 'the database is not migrated (050_published_sites missing): run python -m omni_prod.migrate'


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))

DOMAIN = 'sites.example.net'

if _SKIP is None:
    from site_publish_fixture import Bucket, Outside, content_repository

    from omni_prod.db import DatabasePool
    from omni_prod.site_publish import config as SC
    from omni_prod.site_publish import serve, service
    from omni_prod.site_publish import snapshot as snap
    from omni_prod.site_publish.store import SiteStore
    from omni_prod.workspace import MemoryProjectWorkspace


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture(scope='module')
def pool():
    p = DatabasePool(DATABASE_URL)
    yield p
    p.close()


class World:
    """One customer's project with two approved versions of its site, a store, a bucket and a public address."""

    def __init__(self, pool):
        self.store = SiteStore(pool)
        self.bucket = Bucket()
        self.config = SC.SitesConfig(domain=DOMAIN)
        self.workspace = MemoryProjectWorkspace()
        self.project = f'proj_{uuid.uuid4().hex[:12]}'
        self.account = f'usr_{uuid.uuid4().hex[:12]}'
        self.name = f'shop-{uuid.uuid4().hex[:10]}'
        self.repo1 = content_repository()
        self.repo2 = content_repository(title_suffix=' - new')
        self.v1 = self.workspace.commit(project_id=self.project, repository=self.repo1, message='first')
        self.v2 = self.workspace.commit(project_id=self.project, repository=self.repo2, message='second')
        self.accepted = {self.v1.id, self.v2.id}
        self.outside = Outside(self.store, self.bucket, DOMAIN)
        self.address = self.config.address(self.name)

    def publish(self, version, *, name='default', key=None, fetch=None, account=None, project=None, store=None):
        return service.publish(store=store or self.store, objects=self.bucket, config=self.config, workspace=self.workspace,
                               approved=lambda p, v: v in self.accepted, account_id=account or self.account,
                               project_id=project or self.project, version_id=version.id,
                               name=self.name if name == 'default' else name, idempotency_key=key,
                               fetch=fetch or self.outside)

    def unpublish(self):
        return service.unpublish(store=self.store, config=self.config, account_id=self.account, project_id=self.project)

    def get(self, path='/', host=None):
        return serve.serve(self.store, self.bucket, host or f'{self.name}.{DOMAIN}', path, DOMAIN)

    def site(self):
        return self.store.site_for_project(self.project)

    def page_hash(self, repo):
        return sha(repo['public/index.html'].encode('utf-8'))


@pytest.fixture()
def w(pool):
    return World(pool)


# ---- 1 and 2: the address answers 200 with exactly the approved bytes --------------------------------------------------
def test_the_address_answers_200_with_the_approved_files_bytes_and_the_live_check_read_it_back(w):
    out = w.publish(w.v1, key='k1')
    assert out.ok and out.status == 200 and out.code == 'published', out.body()
    assert out.address == w.address == out.body()['site']['address']          # one string: shown, stored, served
    for path in ('/', '/index.html'):
        status, headers, body = w.get(path)
        assert status == 200 and sha(body) == w.page_hash(w.repo1), path
        assert headers['Content-Type'].startswith('text/html') and headers['ETag'] == f'"{w.page_hash(w.repo1)}"'
    release = w.store.release(out.release_id)
    assert release.status == 'LIVE' and release.version_id == w.v1.id and release.repository_sha256 == w.v1.checksum
    assert release.live_check['ok'] is True and release.live_check['address'] == w.address
    manifest = json.loads(w.bucket.get_bytes(release.manifest_key))
    assert sha(w.bucket.get_bytes(release.manifest_key)) == release.manifest_sha256
    assert manifest['version_id'] == w.v1.id
    assert {e['path']: e['sha256'] for e in manifest['files']} == {'/index.html': w.page_hash(w.repo1)}
    assert w.outside.asked[0] == w.address                                      # the check fetched the public address itself


def test_every_served_file_hashes_to_the_approved_versions_file(w):
    out = w.publish(w.v1)
    manifest = json.loads(w.bucket.get_bytes(w.store.release(out.release_id).manifest_key))
    approved = {'/' + p[len('public/'):]: sha(t.encode('utf-8')) for p, t in w.workspace.get(
        project_id=w.project, version_id=w.v1.id).repository().items() if p.startswith('public/')}
    assert {e['path']: e['sha256'] for e in manifest['files']} == approved
    for path, digest in approved.items():
        assert sha(w.get(path)[2]) == digest


def test_the_approved_version_is_served_even_when_a_newer_one_exists_and_a_later_publish_serves_the_later_one(w):
    assert w.workspace.current(w.project).id == w.v2.id                         # the newest is v2
    w.publish(w.v1)
    assert sha(w.get()[2]) == w.page_hash(w.repo1) != w.page_hash(w.repo2)       # v1 was approved, v1 is served
    w.publish(w.v2)
    assert sha(w.get()[2]) == w.page_hash(w.repo2)


def test_a_version_that_did_not_pass_its_checks_is_not_published_and_nothing_is_written(w):
    w.accepted.discard(w.v2.id)
    out = w.publish(w.v2)
    assert (out.ok, out.status, out.code) == (False, 409, 'not_approved')
    assert w.site() is None and w.bucket.objects == {} and w.get()[0] == 404


def test_a_page_that_cannot_be_a_document_is_refused_with_a_sentence_and_claims_no_name(w):
    bad = dict(w.repo1)
    bad['public/index.html'] = bad['public/index.html'].replace('</body>', '<form method="post" action="/x"></form></body>', 1)
    v = w.workspace.commit(project_id=w.project, repository=bad, message='with a form')
    w.accepted.add(v.id)
    out = w.publish(v)
    assert (out.ok, out.status, out.code) == (False, 422, 'not_a_content_site')
    assert 'עוד אי אפשר לפרסם' in out.body()['message'] and out.body()['message_en']
    assert w.site() is None and w.bucket.objects == {}                          # no name claimed, no byte stored
    assert w.store.name_exists(w.name) is False


def test_a_page_with_a_secret_is_rejected_the_release_says_why_and_the_secret_is_not_in_the_evidence(w):
    secret = 'sk-' + 'A1b2C3d4' * 4
    bad = dict(w.repo1)
    bad['public/index.html'] = bad['public/index.html'].replace('</body>', f'<!-- key: {secret} --></body>', 1)
    v = w.workspace.commit(project_id=w.project, repository=bad, message='leaky')
    w.accepted.add(v.id)
    out = w.publish(v)
    assert (out.ok, out.status, out.code) == (False, 422, 'not_ready')
    assert out.body()['problems'] == [serve_sentence('secrets')]
    release = w.store.release(out.release_id)
    assert release.status == 'REJECTED' and release.reason == 'secrets' and release.manifest_key is None
    assert secret not in json.dumps(release.gates) and secret not in json.dumps(out.body())
    assert w.site().state == 'failed' and w.get()[0] == 404 and w.bucket.objects == {}


def serve_sentence(code):
    from omni_prod.site_publish.words import say
    return say(code)


# ---- 3: a failed publish is loud and what was live stays live --------------------------------------------------------
def test_a_failed_republish_is_not_a_success_says_what_to_do_and_the_previous_address_keeps_answering(w):
    first = w.publish(w.v1)
    live_before = w.site().live_release_id
    stale = Outside(w.store, w.bucket, DOMAIN, wrong={'/': w.repo1['public/index.html'].encode('utf-8')})   # a stale edge
    out = w.publish(w.v2, fetch=stale)
    assert out.ok is False and out.status == 502 and out.code == 'failed_site_kept'
    assert 'נשאר בדיוק כמו שהיה' in out.body()['message'] and 'אפשר לנסות שוב' in out.body()['message']
    assert out.body()['ok'] is False and 'address' not in out.body()
    site = w.site()
    assert site.state == 'published' and site.live_release_id == live_before == first.release_id
    status, _, body = w.get()
    assert status == 200 and sha(body) == w.page_hash(w.repo1)                   # the old address, the old bytes
    failed = w.store.release(out.release_id)
    assert failed.status == 'FAILED' and failed.reason == 'live_check_bytes_differ' and failed.live_check['ok'] is False
    assert w.store.release(first.release_id).retired_at is None                 # not retired by the failed attempt
    assert [e['kind'] for e in w.store.events(site.id)] == ['published', 'republished', 'publish_failed']


def test_a_publish_whose_storage_write_fails_changes_nothing_that_was_live(w):
    first = w.publish(w.v1)
    w.bucket.refuse_puts = True
    out = w.publish(w.v2)
    assert (out.ok, out.status, out.code) == (False, 502, 'failed_site_kept')
    assert w.site().live_release_id == first.release_id
    assert sha(w.get()[2]) == w.page_hash(w.repo1)
    assert w.store.release(out.release_id).status == 'FAILED'


def test_a_failed_first_publish_leaves_nothing_on_air_and_says_so(w):
    out = w.publish(w.v1, fetch=Outside(w.store, w.bucket, DOMAIN, down=True))
    assert (out.ok, out.status, out.code) == (False, 502, 'failed_nothing_live')
    assert 'שום דבר לא עלה לאוויר' in out.body()['message']
    site = w.site()
    assert site.state == 'failed' and site.live_release_id is None
    assert w.get()[0] == 404
    retry = w.publish(w.v1)                                                       # the address is theirs, they can try again
    assert retry.ok and w.site().state == 'published' and sha(w.get()[2]) == w.page_hash(w.repo1)


def test_the_live_check_that_cannot_reach_the_address_is_a_failure_not_a_success(w):
    out = w.publish(w.v1, fetch=lambda url: (_ for _ in ()).throw(TimeoutError('timed out')))
    assert out.ok is False and out.code == 'failed_nothing_live'
    assert w.store.release(out.release_id).reason == 'live_check_unreachable'


def test_a_new_publish_does_not_overwrite_the_files_of_the_one_before(w):
    w.publish(w.v1)
    stale = Outside(w.store, w.bucket, DOMAIN, wrong={'/': b'x'})
    w.publish(w.v2, fetch=stale)                                                  # v2's files are stored, its release fails
    assert w.page_hash(w.repo1) != w.page_hash(w.repo2)
    assert sha(w.get()[2]) == w.page_hash(w.repo1)                                # v1 still answers with v1's bytes
    assert snap.object_key(w.page_hash(w.repo1)) in w.bucket.objects and snap.object_key(w.page_hash(w.repo2)) in w.bucket.objects


def test_a_file_that_changed_in_the_store_is_never_served(w):
    w.publish(w.v1)
    w.bucket.objects[snap.object_key(w.page_hash(w.repo1))] = b'<html>defaced</html>'
    status, _, body = w.get()
    assert status == 502 and b'defaced' not in body
    assert w.get('/index.html')[0] == 502


def test_a_manifest_that_changed_in_the_store_is_never_served(w):
    out = w.publish(w.v1)
    key = w.store.release(out.release_id).manifest_key
    defaced = b'<html>defaced</html>'
    w.bucket.objects[snap.object_key(sha(defaced))] = defaced                   # a file that is self-consistent by its own hash
    w.bucket.objects[key] = w.bucket.objects[key].replace(w.page_hash(w.repo1).encode(), sha(defaced).encode())
    status, _, body = w.get()
    assert status == 502 and b'defaced' not in body                              # only the manifest's own hash can tell


def test_a_switch_that_read_an_old_pointer_is_refused_and_changes_nothing(w):
    first = w.publish(w.v1)
    other = w.publish(w.v2, key='second')
    assert other.ok
    stale = w.store.create_release(site_id=w.site().id, version_id=w.v1.id, repository_sha256=w.v1.checksum,
                                   requested_by='t', idempotency_key='stale')[0]
    w.store.mark_ready(stale.id, manifest_key='sites/manifests/x.json', manifest_sha256='0' * 64, gates=[])
    assert w.store.switch_live(w.site().id, stale.id, expected_previous=first.release_id, actor='t') == 'conflict'
    assert w.site().live_release_id == other.release_id and sha(w.get()[2]) == w.page_hash(w.repo2)


def test_the_cache_lifetime_of_a_page_is_short_and_a_refusal_is_never_cached(w):
    w.publish(w.v1)
    cache = w.get()[1]['Cache-Control']
    assert 's-maxage=30' in cache and 'must-revalidate' in cache and 'max-age=0' in cache
    w.unpublish()
    assert w.get()[1]['Cache-Control'] == 'no-store' and w.get(host=f'nobody.{DOMAIN}')[1]['Cache-Control'] == 'no-store'


def test_a_failed_request_replayed_with_its_key_is_the_same_failure_and_no_second_release(w, pool):
    down = Outside(w.store, w.bucket, DOMAIN, down=True)
    first = w.publish(w.v1, key='retry-me', fetch=down)
    again = w.publish(w.v1, key='retry-me')                                       # the network is back, the key is the same
    assert first.ok is False and again.ok is False and again.release_id == first.release_id
    assert again.code == first.code == 'failed_nothing_live'
    with pool.connection() as conn:
        assert conn.execute('SELECT count(*) FROM site_releases WHERE site_id = %s', (w.site().id,)).fetchone()[0] == 1
    fresh = w.publish(w.v1, key='a-new-click')                                    # a new key is a new attempt
    assert fresh.ok and fresh.release_id != first.release_id


# ---- 4: unpublish -----------------------------------------------------------------------------------------------------
def test_unpublish_takes_the_page_down_keeps_the_address_and_publishing_again_brings_it_back(w):
    w.publish(w.v1)
    assert w.get()[0] == 200
    out = w.unpublish()
    assert (out.ok, out.status, out.code) == (True, 200, 'unpublished') and 'הכתובת שמורה' in out.body()['message']
    for path in ('/', '/index.html', '/anything'):
        status, headers, body = w.get(path)
        assert status == 404 and headers['Cache-Control'] == 'no-store', path
        assert sha(w.repo1['public/index.html'].encode('utf-8')) not in body.decode('utf-8')
    site = w.site()
    assert site.state == 'unpublished' and site.live_release_id is None and site.name == w.name
    assert w.store.release(w.store.events(site.id)[0]['release_id']).retired_at is not None
    again = w.publish(w.v1)
    assert again.ok and again.address == w.address and sha(w.get()[2]) == w.page_hash(w.repo1)


def test_unpublish_is_the_same_answer_twice_and_for_a_site_that_never_went_live(w):
    assert w.unpublish().code == 'not_live'
    w.publish(w.v1)
    assert w.unpublish().code == 'unpublished' and w.unpublish().code == 'not_live'
    assert w.get()[0] == 404


def test_an_unpublished_name_is_not_given_to_anyone_else(w, pool):
    w.publish(w.v1)
    w.unpublish()
    other = World(pool)
    other.name = w.name                                                           # another account wants the name
    out = other.publish(other.v1, key='x')
    assert (out.ok, out.status, out.code) == (False, 409, 'name_taken') and out.suggestion == f'{w.name}-2'
    assert w.site().name == w.name and other.site() is None


# ---- the address ------------------------------------------------------------------------------------------------------
def test_reserved_and_malformed_names_are_refused_before_anything_is_written(w):
    for raw, code in (('admin', 'name_reserved'), ('Admin.', 'name_reserved'), ('WWW', 'name_reserved'),
                      ('prv-abc123', 'name_reserved'), ('my148aishop', 'name_reserved'), ('ab', 'name_not_allowed'),
                      ('a--b', 'name_not_allowed'), ('שלום', 'name_not_allowed')):
        out = w.publish(w.v1, name=raw)
        assert (out.ok, out.status, out.code) == (False, 422, code), raw
    assert w.publish(w.v1, name=None).code == 'name_required'
    assert w.site() is None and w.bucket.objects == {}


def test_a_taken_name_is_never_overwritten_and_the_first_owner_is_untouched(w, pool):
    w.publish(w.v1)
    before = (w.site().id, w.site().live_release_id, w.get()[2])
    intruder = World(pool)
    intruder.name = w.name
    out = intruder.publish(intruder.v1)
    assert out.code == 'name_taken' and out.suggestion
    assert (w.site().id, w.site().live_release_id, w.get()[2]) == before
    assert intruder.store.site_for_project(intruder.project) is None


def test_two_first_publishes_for_one_free_name_exactly_one_wins(w, pool):
    rivals = [World(pool) for _ in range(6)]
    for r in rivals:
        r.name = w.name
    results, barrier = [], threading.Barrier(len(rivals))

    def go(r):
        barrier.wait()
        results.append((r, r.publish(r.v1)))
    threads = [threading.Thread(target=go, args=(r,)) for r in rivals]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    winners = [r for r, o in results if o.ok]
    assert len(results) == 6 and len(winners) == 1, [(o.code) for _, o in results]
    assert sorted(o.code for _, o in results if not o.ok) == ['name_taken'] * 5
    assert w.store.site_by_name(w.name).project_id == winners[0].project
    assert sha(serve.serve(w.store, winners[0].bucket, f'{w.name}.{DOMAIN}', '/', DOMAIN)[2]) == winners[0].page_hash(winners[0].repo1)


def test_the_name_cannot_be_changed_after_the_first_publish(w):
    w.publish(w.v1)
    out = w.publish(w.v2, name='another-name')
    assert (out.ok, out.status, out.code) == (False, 409, 'name_locked')
    assert w.site().name == w.name


# ---- idempotency, other accounts, other hosts -------------------------------------------------------------------------
def test_the_same_request_three_times_is_one_release_one_snapshot_one_event(w):
    outs = [w.publish(w.v1, key='same-key') for _ in range(3)]
    assert all(o.ok for o in outs) and len({o.release_id for o in outs}) == 1
    puts = w.bucket.puts
    w.publish(w.v1, key='same-key')
    assert w.bucket.puts == puts
    events = [e['kind'] for e in w.store.events(w.site().id)]
    assert events == ['published']


def test_publishing_the_version_that_is_already_live_does_no_second_release(w):
    first = w.publish(w.v1, key='a')
    second = w.publish(w.v1, key='b')
    assert second.ok and second.release_id == first.release_id


def test_another_account_cannot_publish_or_take_down_this_site(w):
    w.publish(w.v1)
    out = service.unpublish(store=w.store, config=w.config, account_id='usr_someone_else', project_id=w.project)
    assert out.code == 'not_live' and w.get()[0] == 200
    out = w.publish(w.v2, account='usr_someone_else')
    assert out.ok is False and w.get()[0] == 200 and sha(w.get()[2]) == w.page_hash(w.repo1)


def test_a_suspended_site_is_down_and_cannot_be_published(w, pool):
    w.publish(w.v1)
    with pool.connection() as conn:
        conn.execute("UPDATE published_sites SET state = 'suspended', live_release_id = NULL, suspended_reason = 'test', "
                     "suspended_by = 'operator' WHERE project_id = %s", (w.project,))
    assert w.get()[0] == 404
    out = w.publish(w.v2)
    assert (out.ok, out.status, out.code) == (False, 403, 'suspended') and w.get()[0] == 404


def test_the_public_address_answers_only_for_a_site_under_the_sites_domain(w):
    w.publish(w.v1)
    for host in (f'{w.name}.other.example', DOMAIN, f'a.{w.name}.{DOMAIN}', f'nosuchsite.{DOMAIN}', '.'):
        assert w.get(host=host)[0] == 404, host
    assert w.get(host=f'{w.name.upper()}.{DOMAIN}:443')[0] == 200
    head = serve.serve(w.store, w.bucket, f'{w.name}.{DOMAIN}', '/', DOMAIN, method='HEAD')
    assert head[0] == 200 and head[2] == b''


# ---- the sites app, over HTTP ------------------------------------------------------------------------------------------
def test_the_sites_app_answers_200_with_the_hash_404_after_unpublish_and_405_for_a_write(w):
    from fastapi.testclient import TestClient

    from omni_prod import sites_app
    sites_app._state.clear()
    sites_app._state.update(store=w.store, objects=w.bucket, domain=DOMAIN)
    try:
        client = TestClient(sites_app.app)
        w.publish(w.v1)
        r = client.get('/', headers={'host': f'{w.name}.{DOMAIN}'})
        assert r.status_code == 200 and sha(r.content) == w.page_hash(w.repo1)
        assert client.get('/index.html', headers={'host': f'{w.name}.{DOMAIN}'}).content == r.content
        assert client.post('/', headers={'host': f'{w.name}.{DOMAIN}'}).status_code == 405
        assert client.get('/', headers={'host': f'nobody.{DOMAIN}'}).status_code == 404
        w.unpublish()
        gone = client.get('/', headers={'host': f'{w.name}.{DOMAIN}'})
        assert gone.status_code == 404 and gone.headers['cache-control'] == 'no-store'
    finally:
        sites_app._state.clear()


def test_the_sites_app_unconfigured_answers_503_naming_what_is_missing(monkeypatch):
    from fastapi.testclient import TestClient

    from omni_prod import sites_app
    sites_app._state.clear()
    for name in ('OMNI_SITE_PUBLISH', 'OMNI_SITES_DOMAIN', 'OMNI_DATABASE_URL', 'OMNI_S3_ENDPOINT'):
        monkeypatch.delenv(name, raising=False)
    r = TestClient(sites_app.app).get('/', headers={'host': f'x.{DOMAIN}'})
    assert r.status_code == 503 and 'OMNI_SITE_PUBLISH' in r.text and r.headers['cache-control'] == 'no-store'
