"""The owner's screen of saved characters (2026-12-28): listing and deleting what the libraries keep. The real sprite step, video step, libraries, object-store
class (S3ArtifactStore) and HTTP routes; only the provider transports and the bucket under the store are faked (the bucket lists in pages of two)."""
import base64
import datetime as dt
import hashlib
import io
import json
import logging
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from omni_prod import investor_app as IA
from omni_prod import game_motion as GM
from omni_prod import game_video as GV
from omni_prod import saved_characters as SC
from omni_prod.game_free import builder as B
from omni_prod.pricing import OWNER_ACCOUNT_ID
from omni_prod.repository_assets import envelope
from omni_prod.storage import S3ArtifactStore
from tests.test_game_character_library import CAST, S3, book, draw
from tests.test_game_free import MINIMAL
from tests.test_game_free_sprites import Durable, Transport, sprite_png
from tests.test_game_motion_library import cut          # noqa: F401 -- the autouse fixture: the clip of the fake is no figure on green
from tests.test_venice_video import ENV as VIDEO_ENV, OK, Answer, Venice

TWO = CAST[:2]          # the pilot and the drone: two characters
OLD = dt.datetime(2026, 12, 27, 10, tzinfo=dt.timezone.utc)          # when everything in the bucket was written, unless a test says otherwise


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Painted(Transport):
    """Each character gets a picture of its own (the shared fake answers one picture to every request). The colour comes from the request, not
    from the order of the calls: the pictures are asked for in parallel."""

    def __call__(self, req, **kwargs):
        answer = json.loads(super().__call__(req, **kwargs).read())
        part = answer['candidates'][0]['content']['parts'][0]['inlineData']
        part['data'] = base64.b64encode(sprite_png((220, hashlib.sha256(req.data).digest()[0], 30, 255))).decode()
        return io.BytesIO(json.dumps(answer).encode())


class Clips(Venice):
    """Each clip is its own file (the shared fake answers one clip to every request): the same MP4 with an empty box of its own at the end."""
    count = 0

    def urlopen(self, req, timeout=None):
        answer = super().urlopen(req, timeout)
        if req.full_url.endswith('/video/retrieve'):
            Clips.count += 1
            return Answer(200, OK + (16).to_bytes(4, 'big') + b'free' + Clips.count.to_bytes(8, 'big'), 'video/mp4')
        return answer


class Bucket(S3):
    fail: tuple = ()          # keys (by substring) whose deletion raises
    silent: tuple = ()          # keys (by substring) the store says it deleted and did not
    down = False
    unreadable: tuple = ()          # keys (by substring) whose reading fails, as a store that does not answer
    slow = 0.0          # seconds a read takes
    reading = most_at_once = 0

    def __init__(self):
        super().__init__()
        self.dates, self.gets, self.lists, self.lock = {}, [], [], threading.Lock()

    def get_object(self, Bucket, Key):
        with self.lock:
            self.gets.append(Key)
            self.reading += 1
            self.most_at_once = max(self.most_at_once, self.reading)
        try:
            time.sleep(self.slow)
            if any(x in Key for x in self.unreadable):
                raise OSError('the bucket does not answer')
            return super().get_object(Bucket, Key)
        finally:
            with self.lock:
                self.reading -= 1

    def delete_object(self, Bucket, Key):
        if any(x in Key for x in self.fail):
            raise OSError('https://secret.r2.cloudflarestorage.com/' + Key)
        if not any(x in Key for x in self.silent):
            self.o.pop(Key, None)

    def get_paginator(self, name):
        assert name == 'list_objects_v2'
        bucket = self

        class Pages:
            def paginate(self, Bucket, Prefix):
                bucket.lists.append(Prefix)
                if bucket.down:
                    raise OSError('the bucket does not answer')
                keys = sorted(k for k in bucket.o if k.startswith(Prefix))
                for i in range(0, len(keys), 2):
                    yield {'Contents': [{'Key': k, 'LastModified': bucket.dates.get(k, OLD)} for k in keys[i:i + 2]]}
        return Pages()


def animate(store, build_id, art):
    """The real video step over the drawn characters."""
    v = Clips()
    journal = GV.budget_journal(Durable(), build_id=build_id, env=VIDEO_ENV, picture_cap=40)
    studio = GV.open_studio(build_id, env=VIDEO_ENV, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
    GM.draw_videos(studio, art, looks={x['role']: x['look'] for x in CAST}, shows_person=False, chars_limit=50_000_000, parallel=1)
    return v, art


def real_store(bucket):
    store = S3ArtifactStore.__new__(S3ArtifactStore)
    store.client, store.bucket, store.objects = bucket, 'b', bucket.o
    return store


@pytest.fixture
def kept():
    """A bucket with the two characters of one build and every motion bought for them, and a file that is not the library's."""
    bucket = Bucket()
    store = real_store(bucket)
    _, art = draw(store, 'b1', TWO, transport=Painted())
    _, art = animate(store, 'b1', art)
    bucket.o['repositories/' + 'a' * 64 + '.zip'] = [b'a built game', {}]
    return bucket, store, art


def mine(store, account=OWNER_ACCOUNT_ID):
    return SC.SavedCharacters(store, account_id=account)


def by_name(store):
    return {c['name']: c for c in mine(store).list()}


def keys_of(bucket, part):
    return sorted(k for k in bucket.o if part in k)


def test_the_list_says_each_character_its_picture_date_and_saved_motions(kept):
    bucket, store, art = kept
    listed = by_name(store)
    assert sorted(listed) == ['drone', 'pilot']
    pilot = listed['pilot']
    assert pilot['kind'] == 'hero' and pilot['saved_at'] == '2026-12-27T10:00:00+00:00' and pilot['has_picture']
    assert set(pilot['motions']) == set(art.motions['pilot']) and set(listed['drone']['motions']) == set(art.motions['drone'])
    data, mime = mine(store).picture(pilot['id'])
    assert (data, mime) == art.files[art.sprites['pilot']]


def test_a_deleted_character_is_gone_from_storage_and_never_reused(kept):
    bucket, store, art = kept
    pilot, drone = by_name(store)['pilot'], by_name(store)['drone']
    pilot_picture = art.files[art.sprites['pilot']][0]
    drone_keys = [k for k in bucket.o if sha_of(art.files[art.sprites['drone']][0]) in k or drone['id'][2:] in k]
    clips_before = len(keys_of(bucket, '/clips/'))
    out = mine(store).delete(pilot['id'])
    assert out['deleted'] and out['removed'] > 10
    assert not [k for k in bucket.o if sha_of(pilot_picture) in k or pilot['id'][2:] in k]
    assert not [v for k, v in bucket.o.items() if k.startswith('tenants/') and (v[0] == pilot_picture or b'"pilot"' in v[0])]
    assert 0 < len(keys_of(bucket, '/clips/')) < clips_before          # the pilot's clips went, the drone's stayed
    assert [c['name'] for c in mine(store).list()] == ['drone'] and all(k in bucket.o for k in drone_keys)
    assert set(by_name(store)['drone']['motions']) == set(art.motions['drone'])
    with pytest.raises(SC.CharacterNotFound):
        mine(store).delete(pilot['id'])
    t, again = draw(store, 'b2', TWO, transport=Painted())
    assert len(t.calls) == 1 and book(again) == (['drone'], ['pilot'], [])          # the pilot is drawn (and paid) anew
    v, again = animate(store, 'b2', again)
    assert len(v.queued()) == len(art.motions['pilot'])          # and its motions are bought again; the drone's are not


def test_a_built_game_carries_its_own_files_and_deleting_touches_only_the_libraries(kept):
    bucket, store, art = kept
    t, art = draw(store, 'b2', TWO, transport=Painted())          # a game that took both from the library
    assert not t.calls
    state = B.FreeState(build_id='b2')
    state.art, state.code = art, MINIMAL
    game = B._files(state)
    pictures = {path: envelope(*art.files[path]) for path in art.sprites.values()}
    assert len(pictures) == 2 and all(game[path] == content for path, content in pictures.items())          # the bytes themselves, not a reference
    assert not [c for c in game.values() if 'character-library' in c or 'motion-library' in c]
    outside = {k: v[0] for k, v in bucket.o.items() if '-library/' not in k}
    assert 'repositories/' + 'a' * 64 + '.zip' in outside
    for c in mine(store).list():
        mine(store).delete(c['id'])
    assert {k: v[0] for k, v in bucket.o.items()} == outside and B._files(state) == game


@pytest.mark.parametrize('part', ['/pictures/', '/clips/', 'motion-library/v1/name/', 'motion-library/v1/picture/', 'motion-library/v1/characters/', '/entries/'])
def test_a_deletion_that_stops_half_way_is_said_stays_listed_and_finishes_on_the_next_try(kept, part):
    bucket, store, art = kept
    pilot = by_name(store)['pilot']
    sha = sha_of(art.files[art.sprites['pilot']][0])
    bucket.fail = (part,)
    with pytest.raises(SC.PartlyDeleted):
        mine(store).delete(pilot['id'])
    assert pilot['id'] in [c['id'] for c in mine(store).list()]
    if part != '/pictures/':          # the drawing goes first: from here on no later build takes it
        assert not keys_of(bucket, f'character-library/v1/pictures/{pilot["id"][2:]}')
    bucket.fail = ()
    assert mine(store).delete(pilot['id'])['deleted']
    assert not [k for k in bucket.o if sha in k or pilot['id'][2:] in k]
    assert not [v for k, v in bucket.o.items() if k.startswith('tenants/') and b'"pilot"' in v[0]]
    assert len(keys_of(bucket, '/clips/')) == len(art.motions['drone'])          # no clip of the pilot is left behind


def test_a_store_that_says_deleted_and_keeps_the_file_is_not_believed(kept):
    bucket, store, _ = kept
    pilot = by_name(store)['pilot']
    bucket.silent = ('motion-library/v1/characters/',)
    with pytest.raises(SC.PartlyDeleted):
        mine(store).delete(pilot['id'])
    assert pilot['id'] in [c['id'] for c in mine(store).list()]


def test_a_picture_only_the_motion_library_keeps_is_listed_and_deleted_completely(kept):
    bucket, store, art = kept
    for k in keys_of(bucket, 'character-library'):          # as kept before the drawings had their own library
        del bucket.o[k]
    listed = by_name(store)
    assert sorted(listed) == ['drone', 'pilot'] and listed['pilot']['id'].startswith('p-') and listed['pilot']['has_picture']
    assert set(listed['pilot']['motions']) == set(art.motions['pilot'])
    assert mine(store).picture(listed['pilot']['id'])[0] == art.files[art.sprites['pilot']][0]
    for c in listed.values():
        mine(store).delete(c['id'])
    assert [k for k in bucket.o if k.startswith('tenants/') and 'library' in k] == [] and mine(store).list() == []


def test_what_another_saved_character_also_uses_is_left_to_it():
    """Two characters whose picture is the same bytes (the shared fake provider): the clips are found by the picture, so they stay with the one that is left."""
    bucket = Bucket()
    store = real_store(bucket)
    _, art = draw(store, 'b1', TWO)
    _, art = animate(store, 'b1', art)
    clips, pictures = keys_of(bucket, '/clips/'), keys_of(bucket, 'motion-library/v1/characters/')
    mine(store).delete(by_name(store)['pilot']['id'])
    assert [c['name'] for c in mine(store).list()] == ['drone'] and by_name(store)['drone']['motions']
    assert keys_of(bucket, '/clips/') == clips and keys_of(bucket, 'motion-library/v1/characters/') == pictures
    mine(store).delete(by_name(store)['drone']['id'])
    assert not [k for k in bucket.o if '-library/' in k]


def test_a_clip_that_another_pictures_entry_names_is_left_to_it(kept):
    bucket, store, art = kept
    theirs, clip = entry_of(bucket, art, 'drone', 'picture'), entry_of(bucket, art, 'pilot', 'clip')
    facts = json.loads(bucket.o[theirs][0])
    bucket.o[theirs] = [json.dumps({**facts, 'sha256': clip.rsplit('/', 1)[1][:-4]}).encode(), {}]          # the same clip bytes, for the drone
    mine(store).delete(by_name(store)['pilot']['id'])
    assert clip in bucket.o and theirs in bucket.o


def test_another_account_sees_nothing_and_its_ids_name_nothing(kept):
    bucket, store, _ = kept
    pilot = by_name(store)['pilot']
    other = mine(store, 'usr_someone_else')
    assert other.list() == []
    held = dict(bucket.o)
    for act in (other.picture, other.delete):
        with pytest.raises(SC.CharacterNotFound):
            act(pilot['id'])
    assert bucket.o == held
    for bad in ('c-../../x', 'c-' + 'a' * 63, '', pilot['id'] + '/'):
        with pytest.raises(SC.CharacterNotFound):
            mine(store).delete(bad)


# ---------------------------------------------------------------------------------------------------- cost: what a request asks of the store

def test_a_picture_is_read_from_its_own_objects_without_reading_the_library(kept):
    bucket, store, art = kept
    pilot = by_name(store)['pilot']['id']
    bucket.gets.clear(), bucket.lists.clear()
    assert mine(store).picture(pilot)[0] == art.files[art.sprites['pilot']][0]
    assert len(bucket.gets) <= 3 and not bucket.lists, (bucket.gets, bucket.lists)          # the entry, the absent next one, the picture
    assert all(pilot[2:] in k and f'tenants/{OWNER_ACCOUNT_ID}/' in k for k in bucket.gets)


def test_a_deletion_takes_the_drawing_first_so_an_attempt_that_stops_while_reading_still_counts(kept):
    bucket, store, _ = kept
    pilot = by_name(store)['pilot']['id']
    bucket.unreadable = ('motion-library/v1/picture/',)
    with pytest.raises(OSError):
        mine(store).delete(pilot)
    assert not keys_of(bucket, f'character-library/v1/pictures/{pilot[2:]}') and pilot in [c['id'] for c in mine(store).list()]
    bucket.unreadable = ()
    assert mine(store).delete(pilot)['deleted']


def test_a_deletion_reads_a_few_entries_at_a_time_and_only_the_name_entries_it_needs(kept):
    bucket, store, art = kept
    pilot = by_name(store)['pilot']['id']
    bucket.gets.clear()
    bucket.slow = 0.02
    mine(store).delete(pilot)
    assert 1 < bucket.most_at_once <= SC.WORKERS, bucket.most_at_once
    assert len([k for k in bucket.gets if 'motion-library/v1/name/' in k]) == len(art.motions['pilot'])          # not the drone's


# ---------------------------------------------------------------------------------------------------- "deleted" leaves no clip behind

def entry_of(bucket, art, role, kind):
    """One motion of `role`: the key of its "picture/" entry, of its "name/" entry, or of the clip they name."""
    sha = sha_of(art.files[art.sprites[role]][0])
    picture = keys_of(bucket, f'motion-library/v1/picture/{sha}/')[0]
    facts = json.loads(bucket.o[picture][0])
    tail = picture.rsplit('/', 1)[1]
    name = next(k for k in keys_of(bucket, 'motion-library/v1/name/') if k.endswith(tail) and json.loads(bucket.o[k][0])['character_sha256'] == sha)
    return {'picture': picture, 'name': name, 'clip': picture.split('picture/')[0] + f'clips/{facts["sha256"]}.mp4'}[kind]


@pytest.mark.parametrize('damaged', [('picture', 'name'), ('name',), ('picture',)])
def test_a_clip_with_a_damaged_entry_is_removed_and_so_is_the_entry(kept, damaged):
    bucket, store, art = kept
    pilot = by_name(store)['pilot']['id']
    keys = {kind: entry_of(bucket, art, 'pilot', kind) for kind in ('picture', 'name', 'clip')}
    for kind in damaged:
        bucket.o[keys[kind]][0] = b'bit rot'
    assert mine(store).delete(pilot)['deleted']
    assert not [k for k in keys.values() if k in bucket.o]
    assert len(keys_of(bucket, '/clips/')) == len(art.motions['drone'])


def test_a_clip_of_a_save_that_stopped_before_its_entries_is_removed_and_a_new_one_is_left_and_said(kept):
    bucket, store, _ = kept
    pilot = by_name(store)['pilot']['id']
    root = f'tenants/{OWNER_ACCOUNT_ID}/motion-library/v1/clips/'
    stopped, running = root + 'a' * 64 + '.mp4', root + 'b' * 64 + '.mp4'
    for key in (stopped, running):
        bucket.o[key] = [b'a clip no entry names', {}]
    bucket.dates[running] = dt.datetime.now(dt.timezone.utc)
    with pytest.raises(SC.PartlyDeleted):
        mine(store).delete(pilot)
    assert stopped not in bucket.o and running in bucket.o and pilot in [c['id'] for c in mine(store).list()]
    bucket.dates[running] = OLD          # no entry came for it
    assert mine(store).delete(pilot)['deleted'] and running not in bucket.o


# ---------------------------------------------------------------------------------------------------- damaged and unexpected files

def test_an_entry_that_is_listed_and_answers_absent_stops_the_deletion_and_costs_nobody_a_clip(kept, monkeypatch):
    bucket, store, art = kept
    theirs = [k for k in bucket.o if '/motion-library/' in '/' + k and ('/picture/' in k or '/name/' in k) and json.loads(bucket.o[k][0]).get('role') == 'drone']
    clips = {k for k in bucket.o if k.endswith('.mp4')}
    assert theirs
    real, away = type(store).get_bytes, set(theirs)
    monkeypatch.setattr(type(store), 'get_bytes', lambda self, key: (_ for _ in ()).throw(KeyError(key)) if any(key.endswith(k) or k.endswith(key) for k in away) else real(self, key))
    pilot = by_name(store)['pilot']['id']
    with pytest.raises(SC.PartlyDeleted):
        mine(store).delete(pilot)
    assert clips <= set(bucket.o)          # nothing of the motions was removed
    away.clear()
    assert mine(store).delete(pilot)['deleted'] is True
    assert set(theirs) <= set(bucket.o)


def test_an_old_clip_whose_entry_is_written_during_the_deletion_is_left(kept, monkeypatch):
    bucket, store, art = kept
    entry, clip = entry_of(bucket, art, 'drone', 'picture'), entry_of(bucket, art, 'drone', 'clip')
    away = {k: bucket.o.pop(k) for k in [k for k in bucket.o if ('/picture/' in k or '/name/' in k) and json.loads(bucket.o[k][0]).get('sha256') == clip.rsplit('/', 1)[1][:-4]]}
    assert entry in away
    real = SC.SavedCharacters._motion_steps

    def and_then_it_is_saved_again(self, *a):
        out = real(self, *a)
        assert any(clip.endswith(k.split('/', 1)[-1]) or k.endswith(clip) for k in out[1])          # it was going to be removed as a clip nobody names
        bucket.o.update(away)
        return out
    monkeypatch.setattr(SC.SavedCharacters, '_motion_steps', and_then_it_is_saved_again)
    with pytest.raises(SC.PartlyDeleted):
        mine(store).delete(by_name(store)['pilot']['id'])
    assert clip in bucket.o and entry in bucket.o


def test_a_damaged_entry_does_not_take_the_screen_down_and_goes_with_its_character(kept):
    bucket, store, art = kept
    listed = by_name(store)
    pilot, drone = listed['pilot']['id'], listed['drone']['id']
    record = keys_of(bucket, f'character-library/v1/entries/{pilot[2:]}')[0]
    motion = entry_of(bucket, art, 'pilot', 'picture')
    bucket.o[record][0] = bucket.o[motion][0] = b'bit rot'
    listed = {c['id']: c for c in mine(store).list()}
    assert sorted(listed) == sorted([pilot, drone]) and listed[pilot]['name'] is None and listed[drone]['name'] == 'drone'
    assert mine(store).picture(pilot)[0] == art.files[art.sprites['pilot']][0]
    assert mine(store).delete(pilot)['deleted'] and record not in bucket.o and motion not in bucket.o


@pytest.mark.parametrize('how', ['other bytes', 'not a picture type'])
def test_a_picture_that_is_not_the_one_kept_or_not_a_picture_type_is_not_served(kept, how):
    bucket, store, art = kept
    for k in keys_of(bucket, 'character-library'):
        del bucket.o[k]
    c = by_name(store)['pilot']['id']
    key = keys_of(bucket, f'motion-library/v1/characters/{c[2:]}')[0]
    if how == 'other bytes':
        bucket.o[key] = [art.files[art.sprites['drone']][0], {}]          # a picture, but not this id's
    else:
        video = b'\x00\x00\x00\x18ftypisom' + bytes(12)          # the bytes of its own sha256, and a video
        c = 'p-' + sha_of(video)
        bucket.o[key.rsplit('/', 1)[0] + f'/{sha_of(video)}.png'] = [video, {}]
    with pytest.raises(SC.CharacterNotFound):
        mine(store).picture(c)


def test_an_id_that_is_not_exactly_an_id_names_nothing(kept):
    bucket, store, _ = kept
    pilot = by_name(store)['pilot']['id']
    held = dict(bucket.o)
    for bad in (pilot + 'x', pilot + '/', ' ' + pilot, pilot.upper(), 'c-' + 'a' * 63, 'c-../../x', ''):
        for act in (mine(store).picture, mine(store).delete):
            with pytest.raises(SC.CharacterNotFound):
                act(bad)
    assert bucket.o == held


# ---------------------------------------------------------------------------------------------------- the routes

@pytest.fixture
def web(kept, monkeypatch):
    """Two signed-in accounts on the served app; the saved characters are the first one's (the owner's account for the gate)."""
    bucket, store, art = kept
    monkeypatch.setattr(IA._v28.engine.workspace, 'storage', store, raising=False)
    clients, ids = [], []
    for _ in range(2):
        client = TestClient(IA.app, base_url='https://testserver', headers={'Origin': 'https://testserver', 'Sec-Fetch-Site': 'same-origin'})
        reg = client.post('/api/v28/auth/register', json={'email': f'{uuid.uuid4().hex[:10]}@characters.example', 'password': 'saved-characters-test-1'})
        assert reg.status_code == 200, reg.text
        clients.append(client)
        ids.append(reg.json()['user']['id'])
    # the library was written under the fixed owner id above: it is moved under the signed-up account
    for key in [k for k in bucket.o if k.startswith(f'tenants/{OWNER_ACCOUNT_ID}/')]:
        bucket.o[key.replace(OWNER_ACCOUNT_ID, ids[0])] = bucket.o.pop(key)
    return bucket, clients[0], clients[1], ids, art


def test_the_routes_list_serve_and_delete_for_the_signed_in_owner_only(web):
    bucket, a, b, ids, art = web
    listed = {c['name']: c for c in a.get('/api/v28/me/characters').json()['characters']}
    pilot = listed['pilot']['id']
    got = a.get(f'/api/v28/me/characters/{pilot}/picture')
    assert got.status_code == 200 and got.content == art.files[art.sprites['pilot']][0]
    assert got.headers['content-type'] == 'image/png' and got.headers['cache-control'] == 'private, no-store'
    for header, value in (('x-content-type-options', 'nosniff'), ('content-security-policy', "default-src 'none'; sandbox"),
                          ('cross-origin-resource-policy', 'same-origin')):
        assert got.headers.get(header) == value, (header, got.headers.get(header))
    assert b.get('/api/v28/me/characters').json() == {'characters': []}
    held = dict(bucket.o)
    unknown = 'c-' + '0' * 64
    for method, tail in (('get', '/picture'), ('delete', '')):
        theirs = getattr(b, method)(f'/api/v28/me/characters/{pilot}{tail}')
        nothing = getattr(b, method)(f'/api/v28/me/characters/{unknown}{tail}')
        assert theirs.status_code == nothing.status_code == 404 and theirs.content == nothing.content
    assert bucket.o == held
    anonymous = TestClient(IA.app, base_url='https://testserver')
    assert anonymous.get('/api/v28/me/characters').status_code == 401
    assert anonymous.delete(f'/api/v28/me/characters/{pilot}').status_code == 401
    assert a.delete(f'/api/v28/me/characters/{pilot}').json()['deleted'] is True
    assert [c['name'] for c in a.get('/api/v28/me/characters').json()['characters']] == ['drone']


def test_the_routes_say_a_partial_deletion_and_a_store_that_does_not_answer(web):
    bucket, a, _, _, _ = web
    pilot = next(c for c in a.get('/api/v28/me/characters').json()['characters'] if c['name'] == 'pilot')['id']
    bucket.fail = ('/clips/',)
    got = a.delete(f'/api/v28/me/characters/{pilot}')
    assert got.status_code == 502 and got.json()['detail']['error'] == 'character_partly_deleted'
    assert set(got.json()['detail']['messages']) == {'he', 'en', 'ar'} and 'cloudflarestorage' not in got.text
    bucket.fail, bucket.down = (), True
    for got in (a.get('/api/v28/me/characters'), a.delete(f'/api/v28/me/characters/{pilot}'), a.get(f'/api/v28/me/characters/{pilot}/picture')):
        assert got.status_code == 503 and got.json()['detail']['error'] == 'characters_unavailable' and 'characters' not in got.json()
    bucket.down = False
    assert a.delete(f'/api/v28/me/characters/{pilot}').status_code == 200


@pytest.mark.parametrize('flag,is_owner,offered', [('owner', True, True), ('off', True, False), (None, True, False), ('owner', False, False)])
def test_the_screen_is_offered_only_where_the_character_library_runs(web, monkeypatch, flag, is_owner, offered):
    from omni_prod import pricing
    _, a, _, ids, _ = web
    if flag is None:
        monkeypatch.delenv('OMNI_GAME_VIDEO', raising=False)
    else:
        monkeypatch.setenv('OMNI_GAME_VIDEO', flag)
    if is_owner:
        monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', ids[0])
    me = a.get('/api/v28/me')
    assert me.status_code == 200 and me.json().get('saved_characters', False) is offered


def test_a_mistyped_flag_does_not_break_the_workspace(web, monkeypatch, caplog):
    from omni_prod import pricing
    _, a, _, ids, _ = web
    monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', ids[0])
    monkeypatch.setenv('OMNI_GAME_VIDEO', 'onwer')
    with caplog.at_level(logging.ERROR):
        me = a.get('/api/v28/me')
    assert me.status_code == 200, me.text
    assert 'saved_characters' not in me.json() and 'SAVED_CHARACTERS_FLAG_INVALID' in caplog.text
