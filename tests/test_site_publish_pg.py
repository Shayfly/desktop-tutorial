"""Warehouse 131 (publish to a real address), on REAL PostgreSQL: the four acceptance conditions of WAREHOUSE.md item 131.

 1. after the customer's approval the address answers 200 (read back from outside by the live check, and by the public app);
 2. the bytes served are the approved version's files: the hash of each served file equals the hash in the approved version;
 3. a failed publish is loud (never a 2xx, a sentence with an action) and the address that was live keeps answering;
 4. unpublish works: the address answers 404, the name stays, publishing again returns at the same address.

Real: migration 051, the real store, the real service, the real serve() (what the public app answers), the real workspace
and a REAL content-route repository (the owner's law-firm production row). Doubles: the object store (one external
boundary, `Bucket`), and the network between the check and the public app (`Outside` calls the real serve()). Skipped,
reported, when PostgreSQL is unavailable (M4D2_DATABASE_URL, migrated with python -m omni_prod.migrate, 051 included)."""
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
    return None if have else 'the database is not migrated (051_published_sites missing): run python -m omni_prod.migrate'


_SKIP = _skip_reason()
pytestmark = pytest.mark.skipif(_SKIP is not None, reason=str(_SKIP))

DOMAIN = 'sites.example.net'

if _SKIP is None:
    from site_publish_fixture import Bucket, CachingEdge, Outside, content_repository

    from omni_prod.db import DatabasePool
    from omni_prod.site_publish import config as SC
    from omni_prod.site_publish import store as store_mod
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
        self.pool = pool
        self.project = f'proj_{uuid.uuid4().hex[:12]}'              # the workspace's internal key
        self.owner_project = f'prj_{uuid.uuid4().hex[:12]}'         # the customer's project id (creator_projects.id)
        self.account = f'usr_{uuid.uuid4().hex[:12]}'
        with pool.connection() as conn:                             # the customer's real account and project rows
            conn.execute("INSERT INTO creator_accounts (id, email, password_hash, salt_b64) VALUES (%s, %s, 'x', 'x')",
                         (self.account, f'{self.account}@site.example'))
            conn.execute('INSERT INTO creator_projects (id, owner_id, title) VALUES (%s, %s, %s)',
                         (self.owner_project, self.account, 'site'))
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
                               project_id=project or self.project, owner_project_id=self.owner_project, version_id=version.id,
                               name=self.name if name == 'default' else name, idempotency_key=key,
                               fetch=fetch or self.outside)

    def publish_named(self, name):
        return self.publish(self.v1, name=name)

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
    # Every file of the approved site is published with its own bytes: the page and the section library's fixed scripts
    # under /assets/ (open resources, 2026-11-30), nothing else.
    published = {e['path']: e['sha256'] for e in manifest['files']}
    assert published['/index.html'] == w.page_hash(w.repo1)
    expected = {'/' + k[len('public/'):]: sha(v.encode('utf-8') if isinstance(v, str) else v)
                for k, v in w.repo1.items() if k.startswith('public/')}
    assert published == expected, (sorted(published), sorted(expected))
    q = f'?release={out.release_id}'
    assert w.outside.asked[0] == w.address + q                                  # the check fetched the public address itself
    assert all(u.endswith(q) for u in w.outside.asked), w.outside.asked          # ... with this release's own query string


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
    assert (out.ok, out.status, out.code) == (False, 422, 'form_to_own_address')
    body = out.body()
    assert 'עוד אי אפשר לפרסם' in body['message'] and '/index.html' in body['message'] and '/index.html' in body['message_ar']
    assert 'a form' in body['message_en'] and '/index.html' in body['message_en'] and body['message_ar']
    assert w.site() is None and w.bucket.objects == {}                          # no name claimed, no byte stored
    assert w.store.name_exists(w.name) is False


def test_each_refusal_says_its_own_true_thing_not_the_one_about_visitors_details(w):
    """Review 2026-11-28 (finding 5): a dangling reference, an unserved type and a too-long key are not 'a site that keeps
    visitors' details'; the sentence names the file at fault, and a replay of the same key says the same."""
    assert w.publish(w.v1, key='first-good').ok                                    # the name is claimed: later refusals are releases
    page = w.repo1['public/index.html']
    cases = (('dangling_reference', {**w.repo1, 'public/index.html': page.replace('</body>', '<img src="/img/gone.png"></body>', 1)},
              '/img/gone.png'),
             ('unserved_file_type', {**w.repo1, 'public/photo.png': 'x'}, '/photo.png'),
             ('unsafe_path', {**w.repo1, 'public/.env': 'x'}, '/.env'))
    for code, repo, what in cases:
        v = w.workspace.commit(project_id=w.project, repository=repo, message=code)
        w.accepted.add(v.id)
        out = w.publish(v, key=f'k-{code}')
        assert (out.ok, out.status, out.code) == (False, 422, code), out.body()
        for lang in ('message', 'message_en', 'message_ar'):
            assert what in out.body()[lang], (code, lang)
        assert 'פרטים של מבקרים' not in out.body()['message'] and "visitors' details" not in out.body()['message_en']
        again = w.publish(v, key=f'k-{code}')                                  # the same key: the same words, the same file
        assert out.release_id and again.code == code and again.release_id == out.release_id
        assert what in again.body()['message'] and what in again.body()['message_ar']
        assert w.store.release(out.release_id).status == 'REJECTED'
    assert w.get()[0] == 200 and sha(w.get()[2]) == w.page_hash(w.repo1)            # a refused page never touches what is live


def test_a_key_over_200_characters_is_not_told_the_site_has_to_pass_its_checks(w):
    out = w.publish(w.v1, key='k' * 201)
    assert (out.ok, out.status, out.code) == (False, 422, 'request_invalid')
    assert 'לעבור את הבדיקות' not in out.body()['message'] and 'checks' not in out.body()['message_en']
    assert w.site() is None


def test_a_taken_name_with_no_free_neighbour_does_not_end_in_a_colon(w, pool):
    other = World(pool)
    w.publish(w.v1)
    other.name = w.name
    for n in range(2, 22):                                                        # the 20 neighbours are taken too
        World(pool).publish_named(f'{w.name}-{n}'[:40])
    out = other.publish(other.v1)
    assert out.code == 'name_taken_none' and out.suggestion is None
    for lang in ('message', 'message_en', 'message_ar'):
        assert not out.body()[lang].rstrip().endswith(':'), out.body()[lang]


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
                      ('prv-abc123', 'name_reserved'), ('my148aishop', 'name_reserved'), ('l48ai', 'name_reserved'),
                      ('shop-i48ai', 'name_reserved'), ('one48ai-shop', 'name_reserved'), ('ab', 'name_not_allowed'),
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


# ---- review 2026-11-28 ------------------------------------------------------------------------------------------------
def test_a_republish_within_the_cache_window_is_read_back_fresh_not_reverted(w):
    """Finding 4: the address answers with s-maxage=30. A CDN that caches by full URL holds the first release's bytes; the live
    check of the second release must not be handed them (bytes_differ -> revert -> 'Publishing did not work')."""
    edge = CachingEdge(w.store, w.bucket, DOMAIN)
    assert w.publish(w.v1, fetch=edge).ok
    assert edge.cache, 'the first check left its answers in the cache'
    second = w.publish(w.v2, fetch=edge)
    assert second.ok and second.code == 'published', second.body()
    assert w.store.release(second.release_id).status == 'LIVE' and w.site().live_release_id == second.release_id
    assert edge.hits == 0                                                            # every check URL was new to the cache
    assert sha(w.get()[2]) == w.page_hash(w.repo2)


def test_the_address_ignores_the_query_string_and_a_page_has_a_frame_and_content_policy(w):
    w.publish(w.v1)
    plain = w.get('/')
    for path in ('/?release=rel_x', '/index.html?release=rel_x&_=1', '/?'):
        status, headers, body = w.get(path)
        assert (status, body) == (200, plain[2]), path
    for status, headers, _ in (plain, w.get('/nope.html'), w.get(host=f'nobody.{DOMAIN}')):
        assert headers['X-Frame-Options'] == 'DENY' and "frame-ancestors 'none'" in headers['Content-Security-Policy']
    csp = plain[1]['Content-Security-Policy']
    assert "script-src 'self' 'unsafe-inline'" in csp and "style-src 'self' 'unsafe-inline'" in csp          # its own inline CSS/JS runs
    assert "connect-src 'none'" in csp and "object-src 'none'" in csp and "base-uri 'self'" in csp


def test_the_public_address_has_a_header_policy_the_page_survives(w):
    """The policy must not break the page's own inline style and script: every inline <style>/<script> of the real page is
    allowed by 'unsafe-inline', and no https resource the page loads is outside the policy's https: sources."""
    import re as _re
    w.publish(w.v1)
    html = w.get('/')[2].decode('utf-8')
    csp = w.get('/')[1]['Content-Security-Policy']
    if _re.search(r'<style\b|<script(?![^>]*\bsrc=)(?![^>]*ld\+json)|\bstyle="', html):
        assert "'unsafe-inline'" in csp.split('style-src')[1].split(';')[0]
    for src in _re.findall(r'(?:src|href)="(http://[^"]+)"', html):
        assert False, f'a plain http resource the policy would refuse: {src}'


def _backdate(pool, release_id, seconds):
    with pool.connection() as conn:
        conn.execute("UPDATE site_releases SET requested_at = now() - make_interval(secs => %s) WHERE id = %s", (seconds, release_id))


def test_a_release_a_killed_request_left_pending_stops_answering_busy_after_its_expiry(w, pool):
    """A request killed after the release row but before anything else leaves PENDING. Within the bound the same key is 'busy';
    after it the key says the publish failed, the release is FAILED('abandoned') with an event, and a new key publishes."""
    site, _ = w.store.claim_site(project_id=w.project, owner_project_id=w.owner_project, account_id=w.account, name=w.name)
    stuck, created = w.store.create_release(site_id=site.id, version_id=w.v1.id, repository_sha256=w.v1.checksum,
                                            requested_by='t', idempotency_key='killed')
    assert created and stuck.status == 'PENDING'
    assert w.publish(w.v1, key='killed').code == 'busy'                               # young: still running, for all we know
    _backdate(pool, stuck.id, store_mod.STALE_AFTER_S + 5)
    again = w.publish(w.v1, key='killed')
    assert (again.ok, again.code, again.release_id) == (False, 'failed_nothing_live', stuck.id)
    closed = w.store.release(stuck.id)
    assert (closed.status, closed.reason) == ('FAILED', 'abandoned')
    assert [e['kind'] for e in w.store.events(site.id)] == ['publish_failed'] and w.site().state == 'failed'
    fresh = w.publish(w.v1, key='a-new-click')
    assert fresh.ok and w.get()[0] == 200


def test_a_release_killed_between_the_switch_and_the_live_check_is_taken_off_the_air_after_its_expiry(w, pool):
    """The pointer moved to a READY release and the request died before the live check: the page is on the air unverified. After
    the bound the pointer goes back to the release that was live (never left on an unchecked one)."""
    first = w.publish(w.v1, key='one')
    site = w.site()
    killed = w.store.create_release(site_id=site.id, version_id=w.v2.id, repository_sha256=w.v2.checksum, requested_by='t',
                                    idempotency_key='two')[0]
    shot = snap.build(w.repo2, version_id=w.v2.id, repository_sha256=w.v2.checksum)
    for data in shot.files.values():
        w.bucket.put_bytes(snap.object_key(snap.sha256(data)), data)
    mkey = snap.manifest_key(shot.manifest_sha256)
    w.bucket.put_bytes(mkey, shot.manifest_bytes)
    w.store.mark_ready(killed.id, manifest_key=mkey, manifest_sha256=shot.manifest_sha256, gates=[])
    assert w.store.switch_live(site.id, killed.id, expected_previous=first.release_id, actor='t') == 'ok'
    assert w.publish(w.v2, key='two').code == 'busy'
    _backdate(pool, killed.id, store_mod.STALE_AFTER_S + 5)
    out = w.publish(w.v2, key='two')
    assert out.ok is False and out.code == 'failed_site_kept'
    assert w.site().live_release_id == first.release_id and w.store.release(first.release_id).retired_at is None
    assert sha(w.get()[2]) == w.page_hash(w.repo1) and w.store.release(killed.id).reason == 'abandoned'


def _gone_world(w):
    out = w.publish(w.v1)
    assert out.ok and w.get()[0] == 200
    return w


def test_serving_refuses_a_site_whose_project_is_deleted_without_any_help_from_the_takedown(w, pool):
    """The SECOND guard alone (finding 1): the project row is marked deleted by plain SQL, so no lifecycle hook ran; the page is
    still 'published' in its own table and the public address answers 410 anyway."""
    _gone_world(w)
    with pool.connection() as conn:
        conn.execute('UPDATE creator_projects SET deleted_at = now() WHERE id = %s', (w.owner_project,))
    assert w.site().state == 'published'
    status, headers, _ = w.get()
    assert status == 410 and headers['Cache-Control'] == 'no-store'


def test_serving_refuses_a_site_whose_account_is_marked_for_deletion_or_whose_rows_are_missing(w, pool):
    for status_value, want in (('DELETION_PENDING', 410), ('DELETED', 410), ('SUSPENDED', 200), ('PENDING_VERIFICATION', 200), ('SOMETHING_NEW', 410),
                                ('ACTIVE', 200)):
        world = World(pool)
        _gone_world(world)
        with pool.connection() as conn:
            conn.execute('UPDATE creator_accounts SET account_status = %s WHERE id = %s', (status_value, world.account))
        assert world.get()[0] == want, status_value
    world = _gone_world(World(pool))
    with pool.connection() as conn:                                                  # a hard purge: the project row is gone
        conn.execute('DELETE FROM creator_projects WHERE id = %s', (world.owner_project,))
    assert world.get()[0] == 410
    world = _gone_world(World(pool))
    with pool.connection() as conn:                                                  # a project of ANOTHER account never keeps a site up
        conn.execute("UPDATE creator_projects SET owner_id = (SELECT id FROM creator_accounts WHERE id <> %s LIMIT 1) WHERE id = %s",
                     (world.account, world.owner_project))
    assert world.get()[0] == 410


def test_deleting_a_project_takes_its_site_offline_in_the_same_transaction(w, pool):
    """The FIRST guard alone: the real lifecycle repository's soft_delete, one transaction. The site's own row says
    unpublished (so it stays down even if the second guard were wrong), the release is retired and the event names the cause."""
    from omni_prod.project_lifecycle import PostgresProjectLifecycleRepository
    _gone_world(w)
    release_id = w.site().live_release_id
    PostgresProjectLifecycleRepository(pool).soft_delete(w.account, w.owner_project, '2026-11-28T00:00:00+00:00',
                                                         '2027-11-28T00:00:00+00:00', 'user_request', '2026-11-28T00:00:00+00:00')
    site = w.site()
    assert (site.state, site.live_release_id) == ('unpublished', None) and site.name == w.name
    assert w.store.release(release_id).retired_at is not None
    ev = w.store.events(site.id)[-1]
    assert (ev['kind'], ev['actor'], ev['detail']['reason']) == ('unpublished', 'system:project_deleted', 'project_deleted')
    assert w.get()[0] in (404, 410)
    events_before = len(w.store.events(site.id))
    PostgresProjectLifecycleRepository(pool).soft_delete(w.account, w.owner_project, '2026-11-29T00:00:00+00:00',
                                                         '2027-11-29T00:00:00+00:00', 'again', '2026-11-29T00:00:00+00:00')
    assert len(w.store.events(site.id)) == events_before and w.site().state == 'unpublished'   # a retry is a no-op


def test_a_failed_deletion_transaction_leaves_the_site_up(w, pool, monkeypatch):
    """Both or neither: if the takedown raises, the project is not deleted either (one transaction)."""
    from omni_prod import project_lifecycle as PL
    _gone_world(w)

    def boom(cur, owner_project_id):
        raise RuntimeError('takedown failed')
    monkeypatch.setattr(PL.site_takedown, 'for_project', boom)
    with pytest.raises(RuntimeError):
        PL.PostgresProjectLifecycleRepository(pool).soft_delete(w.account, w.owner_project, '2026-11-28T00:00:00+00:00',
                                                                '2027-11-28T00:00:00+00:00', 'x', '2026-11-28T00:00:00+00:00')
    with pool.connection() as conn:
        assert conn.execute('SELECT deleted_at FROM creator_projects WHERE id = %s', (w.owner_project,)).fetchone()[0] is None
    assert w.site().state == 'published' and w.get()[0] == 200


def test_marking_an_account_for_deletion_takes_all_its_sites_offline_and_other_statuses_do_not(w, pool):
    from omni_prod.identity_lifecycle import PostgresIdentityRepository
    _gone_world(w)
    other = _gone_world(World(pool))
    repo = PostgresIdentityRepository(pool)
    repo.set_account_status(w.account, 'SUSPENDED', '2026-11-28T00:00:00+00:00')
    assert w.site().state == 'published'                                              # a suspension is not a deletion
    repo.set_account_status(w.account, 'DELETION_PENDING', '2026-11-28T00:00:00+00:00')
    site = w.site()
    assert (site.state, site.live_release_id) == ('unpublished', None)
    assert w.store.events(site.id)[-1]['actor'] == 'system:account_deleted'
    assert other.site().state == 'published' and other.get()[0] == 200               # nobody else's site moved


def test_without_migration_051_the_lifecycle_code_still_works(pool, monkeypatch):
    """The lifecycle hooks run on every database. With no site tables they must do nothing (to_regclass), not abort the
    deletion's transaction."""
    from omni_prod.site_publish import takedown
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute('CREATE SCHEMA IF NOT EXISTS no051 ')
        cur.execute('SET LOCAL search_path = no051')
        assert takedown.for_project(cur, 'prj_x') == 0 and takedown.for_account(cur, 'usr_x', 'DELETION_PENDING') == 0
        cur.execute('SELECT 1')
        conn.rollback()


def test_a_host_that_is_not_a_single_valid_label_is_refused_even_by_a_store_that_would_answer(w):
    """serve.label_of is a guard of its own (names.allowed): the database's CHECK keeps invalid names out of the table, so only
    a store that answers for ANY label shows whether the guard is there. This one maps 'a.<name>', '<name>--x' and '<NAME>.'
    spellings onto the real site; the public address must still answer 404 for each."""
    w.publish(w.v1)

    class Loose:
        def site_for_serving(self, label):
            return w.store.site_for_serving(w.name)

        def release(self, release_id):
            return w.store.release(release_id)
    for host in (f'a.{w.name}.{DOMAIN}', f'x..{DOMAIN}', f'-{w.name}.{DOMAIN}', f'{w.name}-.{DOMAIN}', f'{w.name}--x.{DOMAIN}',
                 f'{w.name}_x.{DOMAIN}', f'xn--{w.name}.{DOMAIN}.evil.com'):
        assert serve.serve(Loose(), w.bucket, host, '/', DOMAIN)[0] == 404, host
    assert serve.serve(Loose(), w.bucket, f'{w.name}.{DOMAIN}', '/', DOMAIN)[0] == 200


def test_the_switch_of_one_site_cannot_point_at_a_release_of_another_site(w, pool):
    """switch_live looks the release up by id AND site: a READY release of another customer's site must never become this
    site's live page (the address would serve someone else's bytes)."""
    w.publish(w.v1, key='mine')
    victim = World(pool)
    victim_site, _ = victim.store.claim_site(project_id=victim.project, owner_project_id=victim.owner_project,
                                             account_id=victim.account, name=victim.name)
    theirs, _ = victim.store.create_release(site_id=victim_site.id, version_id=victim.v1.id,
                                            repository_sha256=victim.v1.checksum, requested_by='t', idempotency_key='k')
    victim.store.mark_ready(theirs.id, manifest_key='sites/manifests/x.json', manifest_sha256='1' * 64, gates=[])
    before = w.site().live_release_id
    with pytest.raises(RuntimeError):
        w.store.switch_live(w.site().id, theirs.id, expected_previous=before, actor='t')
    assert w.site().live_release_id == before and w.store.release(theirs.id).status == 'READY'
    assert victim.store.site_for_project(victim.project).live_release_id is None
