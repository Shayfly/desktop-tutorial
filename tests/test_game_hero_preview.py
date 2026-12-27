"""Owner 2026-12-18: the owner's picture becomes the cartoon hero without marking its role by hand, and he sees the hero BEFORE the price and the approval; the
hero he approves is used by the build and is not paid for twice. No real provider: only the HTTP transport (urlopen) is a fake; the real Google connector,
`game_studio_art`, `game_hero_preview` and the worker's wiring run."""
import hashlib
import io
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from omni_prod import game_hero_preview as HP
from omni_prod import game_studio_art as GA
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import build_image_provider
from test_game_free_art import CONSENT, ENV, GAME, OWNER, PHOTO, Durable, Transport, answered, binding, png, provider, worker_engine

PROJECT = 'prj_x'
SHA = hashlib.sha256(PHOTO[0]).hexdigest()


def _answer(store, project, *photos):
    from omni_prod import photo_consent as PC
    for data in photos or (PHOTO[0],):
        if PC.choice_of(store, project_id=project, photo_sha=hashlib.sha256(data).hexdigest()) is None:
            answered(store=store, project=project, photo=data)


def _made(store):
    """What the store holds besides the answers about photos."""
    return {k for k in store.objects if '/consent-' not in k}


def make_preview(transport=None, store=None, role='other', ask=True, **kw):
    t = transport or Transport()
    store = store if store is not None else MemoryArtifactStore()
    if ask:          # the question about the photo was answered on the screen first (photo_consent)
        _answer(store, PROJECT)
    out = HP.preview(provider(t), store=store, translate=lambda s: s, account_id=OWNER, project_id=PROJECT, build_id='pv', description='a karate game', photo=PHOTO, role=role, **kw)
    return t, store, out


# ---- (a) the picture is the person by default, said out loud ------------------------------------------------------------------------
def test_one_picture_with_no_other_role_is_the_person_and_the_report_says_it_was_a_default():
    photo, why, defaulted = GA.pick_person(((PHOTO[0], 'image/png', 'a boy', 'other'),))
    assert photo == (PHOTO[0], 'image/png') and why is None and 'taken as the person' in defaulted


def test_an_explicit_product_or_place_role_and_several_pictures_are_never_made_a_person():
    for role in ('product', 'place'):
        photo, why, defaulted = GA.pick_person(((PHOTO[0], 'image/png', 'x', role),))
        assert photo is None and defaulted is None and 'none was sent' in why
    two = ((PHOTO[0], 'image/png', 'a', 'other'), (PHOTO[0], 'image/png', 'b', 'other'))
    photo, why, _ = GA.pick_person(two)
    assert photo is None and 'none was sent' in why


def test_the_marked_person_wins_and_no_pictures_is_not_an_error():
    pair = ((PHOTO[0], 'image/png', 'a', 'person'), (PHOTO[0], 'image/png', 'b', 'product'))
    assert GA.pick_person(pair)[0] == (PHOTO[0], 'image/png') and GA.pick_person(pair)[2] is None
    assert GA.pick_person(()) == (None, None, None)


def test_the_default_note_reaches_the_public_report():
    plan = GA.ArtPlan(provider(Transport()), lambda x: x, PHOTO, CONSENT, photo_note='the only picture of the brief was taken as the person (x)')
    out = GA.run_plan(plan, build_id='b', description='a game')
    assert 'taken as the person' in GA.public_report(out.report)['photo']['note']


# ---- (b) the preview: the hero alone, one request, kept ----------------------------------------------------------------------------
def test_the_preview_makes_only_the_hero_with_one_request_and_keeps_it():
    t, store, out = make_preview()
    assert len(t.bodies) == 1                                  # no stage backgrounds
    assert out['hero_png'][:8] == b'\x89PNG\r\n\x1a\n' and out['reused'] is False
    assert out['quote_usd'] == '0.15' and out['photo_sha256'] == SHA
    assert store.get_bytes(HP.hero_key(PROJECT, SHA)) == out['hero_png']
    assert 'taken as the person' in out['note'] and "'other'" in out['note']                # the card says it, so the owner can reject it


def test_asking_again_for_the_same_photo_sends_nothing_and_costs_nothing():
    t, store, first = make_preview()
    t2, _, second = make_preview(store=store)
    assert t2.bodies == [] and second['reused'] is True and second['quote_usd'] == '0'
    assert second['hero_sha256'] == first['hero_sha256']


def test_a_picture_marked_as_a_product_or_a_place_gets_no_preview_and_no_request():
    for role in ('product', 'place'):
        t = Transport()
        with pytest.raises(GA.ArtError, match=role):
            make_preview(t, role=role)
        assert t.bodies == []


def test_a_failed_preview_says_so_and_keeps_nothing():
    t, store = Transport(fail_on=(1,)), MemoryArtifactStore()
    with pytest.raises(GA.ArtError, match='no hero preview was made'):
        make_preview(t, store=store)
    assert _made(store) == set()


# ---- the approval is of THAT picture, and the build uses it without paying again -----------------------------------------------------
def test_the_approval_is_by_digest_and_a_different_picture_is_refused():
    _, store, out = make_preview()
    with pytest.raises(GA.ArtError, match='digest differs'):
        HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha='0' * 64)
    assert HP.approved_hero(store, project_id=PROJECT, photo_sha=SHA) is None        # nothing approved: the build makes its own
    HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    assert HP.approved_hero(store, project_id=PROJECT, photo_sha=SHA) == (out['hero_png'], 'image/png')


def test_approving_without_a_preview_is_refused():
    with pytest.raises(GA.ArtError, match='no kept hero preview'):
        HP.approve(answered(project=PROJECT), project_id=PROJECT, photo_sha=SHA, hero_sha='1' * 64)


def test_an_approved_hero_that_changed_afterwards_is_refused_loudly():
    _, store, out = make_preview()
    HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    store.objects[HP.hero_key(PROJECT, SHA)] = b'something else'
    with pytest.raises(GA.ArtError, match='changed since'):
        HP.approved_hero(store, project_id=PROJECT, photo_sha=SHA)


def test_a_rejected_preview_cannot_be_approved_and_an_approved_one_cannot_be_rejected():
    _, store, out = make_preview()
    HP.reject(store, project_id=PROJECT, photo_sha=SHA)
    assert HP.is_rejected(store, project_id=PROJECT, photo_sha=SHA)
    with pytest.raises(GA.ArtError, match='rejected'):
        HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    _, store2, out2 = make_preview()
    HP.approve(store2, project_id=PROJECT, photo_sha=SHA, hero_sha=out2['hero_sha256'])
    with pytest.raises(GA.ArtError, match='already approved'):
        HP.reject(store2, project_id=PROJECT, photo_sha=SHA)
    assert not HP.is_rejected(store2, project_id=PROJECT, photo_sha=SHA)


def test_the_build_with_an_approved_hero_sends_no_hero_request_and_no_photo():
    _, store, out = make_preview()
    t = Transport()
    plan = GA.ArtPlan(provider(t), lambda x: x, PHOTO, CONSENT, ready_hero=(out['hero_png'], 'image/png'))
    result = GA.run_plan(plan, build_id='b', description='a karate game')
    assert len(t.bodies) == GA.STAGES                                              # the five backgrounds only
    assert all(not any('inlineData' in p for p in b['contents'][0]['parts']) for b in t.bodies)
    assert result.hero == 'assets/148ai-hero-1.png' and result.files[result.hero][0] == out['hero_png']
    hero = next(i for i in result.report['images'] if i['role'] == 'hero')
    assert hero['source'] == 'approved-preview' and result.report['photo']['sent'] is False
    assert 'not sent again' in result.report['photo']['reason']
    assert result.report['cost']['quoted_usd'] == str(GA.Decimal('0.15') * GA.STAGES)      # the hero is not in the build's spend


def test_the_worker_reads_the_approved_hero_for_the_photo_and_a_build_without_approval_makes_its_own(monkeypatch):
    from omni_prod import investor_app
    _, store, out = make_preview()
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    monkeypatch.setattr(investor_app, '_v28_pool', object(), raising=False)
    env = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}
    request = dict(GAME, prompt='a game ' + binding(), public_project_id=PROJECT)
    one = ((PHOTO[0], 'image/png', 'my son', 'other'),)
    _, seen = worker_engine(monkeypatch, request, env, image_provider=object(), photos=one)
    assert seen['art_plan'].ready_hero is None and seen['art_plan'].photo is not None            # not approved yet: nothing reused
    assert 'taken as the person' in seen['art_plan'].photo_note
    HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    _, seen = worker_engine(monkeypatch, request, env, image_provider=object(), photos=one)
    assert seen['art_plan'].ready_hero == (out['hero_png'], 'image/png')


def test_the_worker_makes_no_hero_from_a_picture_whose_preview_the_owner_rejected(monkeypatch):
    from omni_prod import investor_app
    _, store, out = make_preview()
    HP.reject(store, project_id=PROJECT, photo_sha=SHA)
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    monkeypatch.setattr(investor_app, '_v28_pool', object(), raising=False)
    request = dict(GAME, prompt='a game ' + binding(), public_project_id=PROJECT)
    _, seen = worker_engine(monkeypatch, request, {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}, image_provider=object(), photos=((PHOTO[0], 'image/png', 'my son', 'other'),))
    plan = seen['art_plan']
    assert plan.photo is None and plan.consent is None and plan.ready_hero is None and 'no character from this photo' in plan.photo_note
    assert seen['photos'] == ()                                      # the photo of the refused character is not in the game either (2026-12-27)


# ---- the routes: owner only, flag off by default, and the card's one request ---------------------------------------------------------
def _client(monkeypatch, account=OWNER, flag='owner', attachment=True, ask=True):
    from fastapi.testclient import TestClient
    from omni_prod import investor_app as IA
    store = MemoryArtifactStore() if not ask else answered(project='prj_x')
    monkeypatch.setenv('OMNI_GAME_FREE_ART', flag)
    monkeypatch.setattr(IA, '_owner', lambda project_id, request: (SimpleNamespace(id=account), None))
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    monkeypatch.setattr(IA, '_v28_pool', object(), raising=False)
    t = Transport()
    monkeypatch.setattr('omni_prod.providers.image_provider.build_image_provider', lambda *a, **k: provider(t))
    monkeypatch.setattr('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: object())
    monkeypatch.setattr(IA, '_routed_gateway', lambda **k: SimpleNamespace(complete=lambda **kw: 'a karate game'))
    repo = SimpleNamespace(get=lambda **kw: {'mime': 'image/png'} if attachment else (_ for _ in ()).throw(KeyError('x')), read=lambda row: PHOTO[0])
    monkeypatch.setattr(IA, '_attachments', lambda: repo)
    monkeypatch.setattr(IA, 'PostgresBuildRepository', lambda pool: SimpleNamespace(latest_for_project=lambda key: None))          # no build of this project is active
    return TestClient(IA.app), store, t


BODY = {'attachment_id': 'att_' + '1' * 32, 'description': 'make me a game from this'}
URL = '/api/v28/projects/prj_x/game-hero-preview'


def test_the_routes_are_off_for_everyone_but_the_owner_and_when_the_flag_is_off(monkeypatch):
    for account, flag in ((OWNER, 'off'), ('usr_someone_else', 'owner')):
        client, store, t = _client(monkeypatch, account, flag)
        assert client.get(URL).json() == {'enabled': False}
        assert client.post(URL, json=BODY).status_code == 404
        assert client.post(URL + '/approve', json={'photo_sha256': SHA, 'hero_sha256': SHA}).status_code == 404
        assert t.bodies == [] and _made(store) == set()


def test_the_owner_previews_then_approves_and_the_build_would_find_it(monkeypatch):
    client, store, t = _client(monkeypatch)
    assert client.get(URL).json() == {'enabled': True}
    r = client.post(URL, json=BODY)
    assert r.status_code == 200 and len(t.bodies) == 1
    got = r.json()
    import base64
    assert hashlib.sha256(base64.b64decode(got['image_base64'])).hexdigest() == got['hero_sha256'] and got['quote_usd'] == '0.15'
    assert client.post(URL, json=BODY).json()['reused'] is True and len(t.bodies) == 1             # asked again: no second request
    bad = client.post(URL + '/approve', json={'photo_sha256': got['photo_sha256'], 'hero_sha256': '2' * 64})
    assert bad.status_code == 409 and bad.json()['detail']['error'] == 'hero_approval_refused'
    ok = client.post(URL + '/approve', json={'photo_sha256': got['photo_sha256'], 'hero_sha256': got['hero_sha256']})
    assert ok.status_code == 200 and HP.approved_hero(store, project_id='prj_x', photo_sha=got['photo_sha256'])[0] == base64.b64decode(got['image_base64'])


def test_the_owner_rejects_through_the_route_and_the_route_is_off_for_others(monkeypatch):
    client, store, t = _client(monkeypatch)
    got = client.post(URL, json=BODY).json()
    assert client.post(URL + '/reject', json={'photo_sha256': got['photo_sha256']}).json() == {'rejected': True, 'photo_sha256': got['photo_sha256'], 'build': None}
    assert HP.is_rejected(store, project_id='prj_x', photo_sha=got['photo_sha256'])
    late = client.post(URL + '/approve', json={'photo_sha256': got['photo_sha256'], 'hero_sha256': got['hero_sha256']})
    assert late.status_code == 409
    other, store2, _ = _client(monkeypatch, 'usr_someone_else', 'owner')
    assert other.post(URL + '/reject', json={'photo_sha256': SHA}).status_code == 404 and _made(store2) == set()


def test_a_missing_attachment_and_a_failed_provider_are_said_loudly(monkeypatch):
    client, store, t = _client(monkeypatch, attachment=False)
    assert client.post(URL, json=BODY).status_code == 404
    client, store, t = _client(monkeypatch)
    t.fail_on = {1}
    r = client.post(URL, json=BODY)
    assert r.status_code == 422 and r.json()['detail']['error'] == 'hero_preview_failed' and _made(store) == set()


# ---- review of #805 (B-1): a second DIFFERENT photo in the same project is a new request, not a reused idempotency key ---------------
def _two_photo_client(monkeypatch):
    from fastapi.testclient import TestClient
    from omni_prod import investor_app as IA
    store, journal, t = MemoryArtifactStore(), Durable(), Transport()
    photos = {'att_' + '1' * 32: PHOTO[0], 'att_' + '2' * 32: png('blue', (90, 70))}
    _answer(store, 'prj_x', *photos.values())
    monkeypatch.setenv('OMNI_GAME_FREE_ART', 'owner')
    monkeypatch.setattr(IA, '_owner', lambda project_id, request: (SimpleNamespace(id=OWNER), None))
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    monkeypatch.setattr(IA, '_v28_pool', object(), raising=False)
    monkeypatch.setattr('omni_prod.providers.image_provider.build_image_provider',
                        lambda env, journal=None, artifact_store=None, **k: build_image_provider(ENV, journal=journal_shared, artifact_store=MemoryArtifactStore(), urlopen=t))
    journal_shared = journal                                          # ONE durable journal for every request, as production has
    monkeypatch.setattr('omni_prod.providers.image_provider.PostgresSubmissionJournal', lambda pool: journal_shared)
    monkeypatch.setattr(IA, '_routed_gateway', lambda **k: SimpleNamespace(complete=lambda **kw: 'a karate game'))
    repo = SimpleNamespace(get=lambda **kw: {'mime': 'image/png', 'id': kw['attachment_id']}, read=lambda row: photos[row['id']])
    monkeypatch.setattr(IA, '_attachments', lambda: repo)
    return TestClient(IA.app), store, t, list(photos)


def test_a_second_different_photo_in_the_same_project_is_previewed_not_refused(monkeypatch):
    client, store, t, ids = _two_photo_client(monkeypatch)
    first = client.post(URL, json={**BODY, 'attachment_id': ids[0]})
    second = client.post(URL, json={**BODY, 'attachment_id': ids[1]})
    assert first.status_code == 200 and second.status_code == 200, (first.text[:200], second.text[:200])
    assert first.json()['photo_sha256'] != second.json()['photo_sha256'] and len(t.bodies) == 2


def test_a_rejected_photo_is_not_previewed_and_paid_for_again(monkeypatch):
    _, store, out = make_preview()
    HP.reject(store, project_id=PROJECT, photo_sha=SHA)
    t = Transport()
    with pytest.raises(GA.ArtError, match='rejected'):
        make_preview(t, store=store)
    assert t.bodies == []


# ---- production 2026-12-19: the PRODUCTION store class (S3ArtifactStore over boto3) says a missing key with ClientError NoSuchKey, not KeyError ----
class FakeS3Client:
    """Only the boto3 client is faked: the production S3ArtifactStore (put_bytes, get_bytes, its checksum) runs. A missing key raises botocore's own
    ClientError with the code NoSuchKey, exactly what R2 answers; `fail` makes every read an AccessDenied (a real failure, not absence)."""

    def __init__(self, fail=None):
        self.objects, self.fail = {}, fail

    def _error(self, code):
        from botocore.exceptions import ClientError
        return ClientError({'Error': {'Code': code, 'Message': 'x'}}, 'GetObject')

    def put_object(self, *, Bucket, Key, Body, Metadata=None, **kw):
        self.objects[Key] = (bytes(Body), dict(Metadata or {}))

    def get_object(self, *, Bucket, Key):
        if self.fail:
            raise self._error(self.fail)
        if Key not in self.objects:
            raise self._error('NoSuchKey')
        data, meta = self.objects[Key]
        return {'Body': io.BytesIO(data), 'Metadata': meta}


def s3_store(fail=None):
    from omni_prod.storage import S3ArtifactStore
    store = S3ArtifactStore.__new__(S3ArtifactStore)      # no network: only the client is replaced
    store.bucket, store.client = 'b', FakeS3Client(fail)
    return store


def test_the_first_preview_on_the_production_store_class_treats_a_missing_key_as_the_first_time():
    store = s3_store()
    t, _, out = make_preview(store=store)
    assert len(t.bodies) == 1 and out['reused'] is False and HP.hero_key(PROJECT, SHA) in store.client.objects
    t2, _, again = make_preview(store=store)
    assert t2.bodies == [] and again['reused'] is True
    assert HP.approved_hero(store, project_id=PROJECT, photo_sha=SHA) is None and not HP.is_rejected(store, project_id=PROJECT, photo_sha=SHA)
    HP.approve(store, project_id=PROJECT, photo_sha=SHA, hero_sha=out['hero_sha256'])
    assert HP.approved_hero(store, project_id=PROJECT, photo_sha=SHA)[0] == out['hero_png']


def test_a_real_store_failure_is_not_taken_for_absence():
    from botocore.exceptions import ClientError
    t = Transport()
    with pytest.raises(ClientError):
        make_preview(t, store=s3_store(fail='AccessDenied'))
    assert t.bodies == []                                           # nothing was asked of the provider when the store could not be read


def test_the_route_on_the_production_store_class_works_the_first_time_and_says_a_store_failure_plainly(monkeypatch):
    client, _store, t = _client(monkeypatch)
    from omni_prod import investor_app as IA
    prod = answered(store=s3_store(), project='prj_x')
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=prod))), raising=False)
    first = client.post(URL, json=BODY)
    assert first.status_code == 200 and first.json()['reused'] is False
    ok = client.post(URL + '/approve', json={'photo_sha256': first.json()['photo_sha256'], 'hero_sha256': first.json()['hero_sha256']})
    assert ok.status_code == 200
    broken = s3_store(fail='AccessDenied')
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=broken))), raising=False)
    for path, body in ((URL, BODY), (URL + '/approve', {'photo_sha256': SHA, 'hero_sha256': SHA}), (URL + '/reject', {'photo_sha256': SHA})):
        r = client.post(path, json=body)
        assert r.status_code == 502 and r.json()['detail']['error'] == 'hero_preview_unavailable', (path, r.status_code, r.text[:200])
        assert 'ClientError' in r.json()['detail']['message']


# ---- review of #808: the money sentence is true per step, and a missing stored picture is said plainly -------------------------------------
def _s3_failing_put():
    store = s3_store()
    def boom(**kw):
        from botocore.exceptions import ClientError
        raise ClientError({'Error': {'Code': 'InternalError', 'Message': 'x'}}, 'PutObject')
    store.client.put_object = boom
    return store


def test_a_store_write_failing_after_the_provider_answered_says_it_may_have_been_charged(monkeypatch):
    client, _store, t = _client(monkeypatch)
    from omni_prod import investor_app as IA
    monkeypatch.setattr('omni_prod.photo_consent.choice_of', lambda *a, **k: 'video')          # answered before the storage broke
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=_s3_failing_put()))), raising=False)
    r = client.post(URL, json=BODY)
    assert len(t.bodies) == 1                                       # Google WAS asked and answered
    assert r.status_code == 502 and 'may have been charged once; asking again does not pay again' in r.json()['detail']['message']
    assert 'nothing was approved or charged' not in r.json()['detail']['message']


def test_approve_and_reject_failures_still_say_nothing_was_charged(monkeypatch):
    client, _store, t = _client(monkeypatch)
    from omni_prod import investor_app as IA
    monkeypatch.setattr(IA, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=s3_store(fail='AccessDenied')))), raising=False)
    for path, body in ((URL + '/approve', {'photo_sha256': SHA, 'hero_sha256': SHA}), (URL + '/reject', {'photo_sha256': SHA})):
        r = client.post(path, json=body)
        assert r.status_code == 502 and 'nothing was approved or charged by this step' in r.json()['detail']['message']


def _client_with_read(monkeypatch, read):
    client, store, t = _client(monkeypatch)
    from omni_prod import investor_app as IA
    repo = SimpleNamespace(get=lambda **kw: {'mime': 'image/png'}, read=read)
    monkeypatch.setattr(IA, '_attachments', lambda: repo)
    return client, t


def test_a_picture_object_missing_from_storage_is_a_404_and_another_read_failure_is_a_plain_502(monkeypatch):
    from botocore.exceptions import ClientError
    def read(code):
        def f(row):
            raise ClientError({'Error': {'Code': code, 'Message': 'x'}}, 'GetObject')
        return f
    client, t = _client_with_read(monkeypatch, read('NoSuchKey'))
    assert client.post(URL, json=BODY).status_code == 404 and t.bodies == []
    client, t = _client_with_read(monkeypatch, read('AccessDenied'))
    r = client.post(URL, json=BODY)
    assert r.status_code == 502 and 'charged' in r.json()['detail']['message'] and 'may have been' not in r.json()['detail']['message'] and t.bodies == []


def test_photos_from_request_says_a_picture_gone_from_storage_in_plain_words(monkeypatch):
    from botocore.exceptions import ClientError
    from omni_prod import attachments
    request = dict(GAME, prompt='a game ' + binding(sha='b' * 64), public_project_id=PROJECT)

    def fake(read):
        class Repo:
            def __init__(self, pool, store): pass
            def get(self, **kw): return {'sha256': 'b' * 64, 'mime': 'image/png'}
            def read(self, row): return read()
        return Repo
    def gone():
        raise ClientError({'Error': {'Code': 'NoSuchKey', 'Message': 'x'}}, 'GetObject')
    monkeypatch.setattr(attachments, 'AttachmentRepository', fake(gone))
    with pytest.raises(GA.ArtError, match='no longer in storage'):
        GA.photos_from_request(request, pool=object(), store=object())
    def denied():
        raise ClientError({'Error': {'Code': 'AccessDenied', 'Message': 'x'}}, 'GetObject')
    monkeypatch.setattr(attachments, 'AttachmentRepository', fake(denied))
    with pytest.raises(ClientError):
        GA.photos_from_request(request, pool=object(), store=object())
