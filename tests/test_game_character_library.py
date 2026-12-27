"""Saved character drawings (the owner 2026-12-27: "שמירת ציור הדמות, תעשה, נתחיל לייצר דמויות ונשמור אותם במאגר"). The real sprite step, Google image
provider, journal and object store, then the real video step over the same pictures; only the HTTP transports and the cutting of a clip are faked.
What this cannot prove: that the model names and describes a character in the same words in another build (only the same words are the same character)."""
import io
import json
import types
from decimal import Decimal

import pytest
from botocore.exceptions import ClientError
from PIL import Image, ImageDraw

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.game_free import builder as B
from omni_prod.storage import S3ArtifactStore
from omni_prod.game_motion_library import Characters
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests import test_game_free_art as FA
from tests.test_game_free_sprites import CONSENT, PHOTO, Durable, Transport, opaque, provider
from tests.test_game_motion_library import cut          # noqa: F401 -- the autouse fixture: the clip of the fake is no figure on green
from tests.test_venice_video import ENV as VIDEO_ENV, OK, Venice

CAST = [{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot in an orange suit'}, {'role': 'drone', 'kind': 'enemy', 'look': 'a small red drone'},
        {'role': 'coin', 'kind': 'collectible', 'look': 'a gold coin'}]


def draw(store, build_id, sprites=CAST, *, look=None, transport=None, library=True):
    t = transport or Transport()
    art = GA.ArtResult(look=look, english='a space courier game')
    GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=sprites, reference='off', characters=Characters(store, account_id=OWNER_ACCOUNT_ID) if library else None)
    return t, art


def book(art):
    b = art.report['character_library']
    return [x['role'] for x in b['reused']], sorted(b['drawn']), [x['role'] for x in b['errors']]


def saved(store, part='character-library/'):
    return {k: v for k, v in store.objects.items() if part in k}


def test_the_next_build_of_the_same_character_is_not_drawn_and_carries_the_same_bytes():
    store = MemoryArtifactStore()
    t, first = draw(store, 'b1')
    assert len(t.calls) == 3 and book(first) == ([], ['drone', 'pilot'], [])
    assert saved(store) and all(k.startswith(f'tenants/{OWNER_ACCOUNT_ID}/character-library/') for k in saved(store))
    again = [dict(CAST[0], role='pilot', look='  A girl PILOT in an orange   suit '), CAST[1], CAST[2]]          # case and spacing are not another character
    t, art = draw(store, 'b2', again)
    assert len(t.calls) == 1          # the coin: an item is no character
    assert book(art) == (['pilot', 'drone'], [], []) and str(art.spend['quoted']) == '0.0336'
    for role in ('pilot', 'drone'):
        assert art.files[art.sprites[role]] == first.files[first.sprites[role]]
    rows = {r['role']: r for r in art.report['roles']}
    assert rows['pilot']['note'] == GA.SAVED_NOTE and rows['pilot']['quoted_usd'] is None and rows['pilot']['source'] == 'google'
    assert [i['source'] for i in art.report['images'] if i['role'] == 'drone'] == ['library']


@pytest.mark.parametrize('change', [{'look': 'a girl pilot in a blue suit'}, {'role': 'captain'}, {'kind': 'npc'}])
def test_another_name_description_or_kind_is_drawn_anew(change):
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    t, art = draw(store, 'b2', [dict(CAST[0], **change)])
    assert len(t.calls) == 1 and book(art)[0] == []


def test_another_art_style_is_drawn_anew():
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    t, art = draw(store, 'b2', CAST[:1], look='realistic-3d')
    assert len(t.calls) == 1 and book(art)[0] == []


def test_without_the_library_nothing_is_kept_and_the_report_says_nothing_of_it():
    store = MemoryArtifactStore()
    _, art = draw(store, 'b1', library=False)
    assert not saved(store) and 'character_library' not in art.report


@pytest.mark.parametrize('damage', ['missing', 'damaged', 'entry'])
def test_a_picture_that_cannot_be_trusted_is_drawn_again_said_and_replaced(damage):
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    part = '/entries/' if damage == 'entry' else '/pictures/'
    (name,) = [k for k in saved(store) if part in k]
    if damage == 'missing':
        del store.objects[name]
    else:
        store.objects[name] = b'not what was kept'
    t, art = draw(store, 'b2', CAST[:1])
    assert len(t.calls) == 1 and book(art) == ([], ['pilot'], ['pilot']) and 'drawn again' in art.report['character_library']['errors'][0]['reason']
    t, art = draw(store, 'b3', CAST[:1])
    assert not t.calls and book(art) == (['pilot'], [], [])


def test_a_library_that_cannot_be_read_draws_replaces_nothing_and_buys_no_motion_again():
    class Flaky(MemoryArtifactStore):
        down = False

        def get_bytes(self, key):
            if self.down and 'character-library' in key:
                raise OSError('storage is down')
            return super().get_bytes(key)
    store = Flaky()
    draw(store, 'b1', CAST[:2])
    kept = dict(saved(store))
    store.down = True
    t, art = draw(store, 'b2', CAST[:2])
    store.down = False
    assert len(t.calls) == 2 and art.sprites['pilot'] and saved(store) == kept
    errors = art.report['character_library']['errors']
    assert [e['role'] for e in errors] == ['pilot', 'drone'] and all(e['unread'] and e['reason'].startswith('OSError: ') and 'storage is down' not in e['reason'] for e in errors)
    v, art = animate(store, 'b2', art)
    assert not v.queued() and art.report['video']['character_unread']['roles'] == ['drone', 'pilot']


def test_no_drawing_made_from_a_photo_is_kept():
    """The photo's consent covers drawing the person for this game, not keeping the drawing: neither the hero of the photo nor a cast drawn around it."""
    store = MemoryArtifactStore()
    store = Spy()
    for build_id in ('b1', 'b2'):          # the same photo again: drawn again, and nothing is looked up
        t = Transport()
        art = GA.generate(provider(t, store=store), build_id=build_id, description='a space courier game', translate=lambda s: s, photo=PHOTO, consent=CONSENT)
        GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=CAST[1:2], reference='player', consent=CONSENT, characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
        assert art.hero and len(t.calls) == 2 + GA.STAGES and not saved(store) and 'character_library' not in art.report, build_id
        assert not [k for k in store.read if 'character-library' in k], build_id


def test_a_cast_drawn_around_another_hero_drawing_is_drawn_anew():
    store = MemoryArtifactStore()
    for build_id, colour, reused in (('b1', 'orange', []), ('b2', 'orange', ['drone']), ('b3', 'purple', [])):
        t = Transport()
        art = GA.ArtResult(english='a space courier game', report={'roles': [{'role': 'pilot', 'kind': 'hero', 'source': 'google'}]})
        art.files['p.png'], art.sprites['pilot'] = (opaque(colour, (80, 80)), 'image/png'), 'p.png'
        art.decided.add('pilot')
        GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=CAST[1:2], reference='player', consent=CONSENT, characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
        assert book(art)[0] == reused and len(t.calls) == 1 - len(reused), build_id


def animate(store, build_id, art):
    v = Venice()
    journal = GV.budget_journal(Durable(), build_id=build_id, env=VIDEO_ENV, picture_cap=40)
    studio = GV.open_studio(build_id, env=VIDEO_ENV, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
    GM.draw_videos(studio, art, looks={x['role']: x['look'] for x in CAST}, shows_person=False, chars_limit=50_000_000, parallel=1)
    return v, art


def test_the_saved_motions_match_the_saved_character_so_the_next_build_pays_for_neither():
    store = MemoryArtifactStore()
    t, art = draw(store, 'b1', CAST[:2])
    v, art = animate(store, 'b1', art)
    bought = len(v.queued())
    assert len(t.calls) == 2 and bought == 12
    t, art = draw(store, 'b2', CAST[:2])
    v, art = animate(store, 'b2', art)
    assert not t.calls and not v.seen and len(art.report['video']['library_hits']) == bought and art.report['video']['quoted_usd'] == '0'


@pytest.mark.parametrize('video,kept', [('off', False), ('owner', True)])
def test_the_worker_opens_the_library_only_with_the_motion_library(monkeypatch, video, kept):
    from omni_prod import investor_app
    store = MemoryArtifactStore()
    monkeypatch.setattr(investor_app, '_v28', types.SimpleNamespace(engine=types.SimpleNamespace(workspace=types.SimpleNamespace(storage=store))), raising=False)
    env = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner', 'OMNI_GAME_VIDEO': video, 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video', 'GEMINI_API_KEY': 'k'}
    asked = dict(FA.GAME, economics_quote={'components': {'generation': 1}})          # a build with no quote counts as the nightly self-test
    _, seen = FA.worker_engine(monkeypatch, asked, env, image_provider=object())
    plan = seen['art_plan']
    assert (plan.characters is not None) is kept and (plan.video is not None) is kept
    if kept:
        assert plan.characters.store is store and plan.characters.root == f'tenants/{OWNER_ACCOUNT_ID}/character-library/v1/'


def test_the_art_file_of_the_game_says_which_were_reused_and_which_drawn():
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    _, art = draw(store, 'b2', CAST[:2])
    state = B.FreeState(build_id='b2')
    state.art, state.code = art, ''
    assert B.art_file(state)['character_library']['reused'][0]['role'] == 'pilot' and B.art_file(state)['character_library']['drawn'] == ['drone']


def cartoon():
    """A photo's cartoon as the hero art of a game: a figure on green."""
    im = Image.new('RGB', (200, 200), (0, 255, 0))
    ImageDraw.Draw(im).rectangle((60, 30, 140, 180), fill=(200, 40, 40))
    out = io.BytesIO()
    im.save(out, 'PNG')
    return out.getvalue()


class Spy(MemoryArtifactStore):
    def __init__(self):
        super().__init__()
        self.read = []

    def get_bytes(self, key):
        self.read.append(key)
        return super().get_bytes(key)


@pytest.mark.parametrize('route', ['venice_video', 'google_video'])
@pytest.mark.parametrize('drawn', ['around the photo', 'without it', 'before the mark'])
def test_nothing_made_from_a_photo_is_kept_or_looked_up_by_the_motion_library(route, drawn, monkeypatch):
    store, t = Spy(), Transport()
    art = GA.ArtResult(english='a space courier game')
    art.hero, art.report['roles'] = 'assets/148ai-hero-1.png', []
    art.files[art.hero] = (cartoon(), 'image/png')
    GA.draw_sprites(provider(t, store=store), art, build_id='b1', sprites=CAST[1:2], reference='off' if drawn == 'without it' else 'player', consent=CONSENT,
                    characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
    row = next(r for r in art.report['roles'] if r['role'] == 'drone')
    assert row['from_photo'] is (drawn != 'without it')
    if drawn == 'before the mark':
        del row['from_photo']
    env = {**VIDEO_ENV, 'OMNI_MEDIA_PROVIDER_VIDEO': route, 'GEMINI_API_KEY': 'k'}
    journal = GV.budget_journal(Durable(), build_id='b1', env=env, picture_cap=40)
    studio = GV.open_studio('b1', env=env, journal=journal, artifact_store=store, urlopen=Venice().urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
    if route == 'google_video':
        monkeypatch.setattr(GM, 'make_clip', lambda studio, *, role, **k: GV.Clip(role, OK, 3.0, 640, 360, False, Decimal('0.12'), False, '', 'g1', 'x', False, ()))
    del store.read[:]
    GM.draw_videos(studio, art, looks={'drone': 'a small red drone'}, shows_person=lambda r, k: k == 'hero', consent=CONSENT, chars_limit=50_000_000)
    assert art.motions['hero'] and art.motions['drone']          # both got their clips
    kept = [json.loads(v) for k, v in saved(store, 'motion-library/').items() if k.endswith('.json')]
    assert sorted({e['role'] for e in kept}) == (['drone'] if drawn == 'without it' else [])
    if drawn != 'without it':
        assert not saved(store, 'motion-library/') and not [k for k in store.read if 'motion-library' in k]


class S3:
    """The bucket under the real S3ArtifactStore."""
    def __init__(self):
        self.o = {}

    def put_object(self, **k):
        body = k['Body']
        self.o[k['Key']] = [body if isinstance(body, bytes) else body.read(), k.get('Metadata') or {}]
        return {'ETag': '"x"'}

    def _found(self, key):
        if key not in self.o:
            raise ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')
        return self.o[key]

    def get_object(self, Bucket, Key):
        body, meta = self._found(Key)
        return {'Body': io.BytesIO(body), 'Metadata': meta, 'ContentLength': len(body)}

    def head_object(self, Bucket, Key):
        body, meta = self._found(Key)
        return {'Metadata': meta, 'ContentLength': len(body), 'ETag': '"x"'}


@pytest.mark.parametrize('part', ['/pictures/', '/entries/'])
def test_an_object_the_real_store_finds_damaged_is_drawn_again_once_and_replaced(part):
    bucket = S3()
    store = S3ArtifactStore.__new__(S3ArtifactStore)
    store.client, store.bucket, store.kms_key_id, store.objects = bucket, 'b', None, bucket.o
    draw(store, 'b1', CAST[:1])
    (name,) = [k for k in bucket.o if 'character-library' in k and part in k]
    assert bucket.o[name][1].get('sha256')          # what makes the real store refuse other bytes
    bucket.o[name][0] = b'bit rot'
    t, art = draw(store, 'b2', CAST[:1])
    error = art.report['character_library']['errors'][0]
    assert len(t.calls) == 1 and not error.get('unread') and 'damaged' in error['reason']
    v, art = animate(store, 'b2', art)
    assert v.queued() and art.motions['pilot']
    t, art = draw(store, 'b3', CAST[:1])
    assert not t.calls and book(art) == (['pilot'], [], [])


class Flaky(MemoryArtifactStore):
    failures = 0

    def get_bytes(self, key):
        if self.failures and 'character-library' in key:
            self.failures -= 1
            raise OSError('https://acct.r2.cloudflarestorage.com/bucket/' + key)
        return super().get_bytes(key)


def test_one_failed_read_is_asked_again(monkeypatch):
    monkeypatch.setattr(GA, 'LIBRARY_RETRY_S', (0, 0))
    store = Flaky()
    draw(store, 'b1', CAST[:1])
    store.failures = 1
    t, art = draw(store, 'b2', CAST[:1])
    assert not t.calls and book(art) == (['pilot'], [], [])


@pytest.mark.parametrize('had_one', [True, False])
def test_a_library_that_answers_later_gives_the_character_its_motions(monkeypatch, had_one):
    monkeypatch.setattr(GA, 'LIBRARY_RETRY_S', (0, 0))
    store = Flaky()
    if had_one:
        _, first = draw(store, 'b1', CAST[:1])
        kept_picture = first.files[first.sprites['pilot']][0]
    store.failures = 3          # the whole of one reading
    t, art = draw(store, 'b2', CAST[:1])
    assert art.report['character_library']['errors'][0]['unread']
    art.files[art.sprites['pilot']] = (opaque('purple', (80, 80)), 'image/png')          # the new drawing is another one than the kept
    files = {B.ART_FILE: json.dumps(B.art_file(state_of(art)))}
    assert 'r2.cloudflarestorage' not in files[B.ART_FILE] and OWNER_ACCOUNT_ID not in files[B.ART_FILE]
    store.failures = 3          # still down in the first video round
    GA.reread_characters(art, Characters(store, account_id=OWNER_ACCOUNT_ID))
    v, art = animate(store, 'b2', art)
    assert not v.queued() and art.report['video']['character_unread']['roles'] == ['pilot']
    GA.reread_characters(art, Characters(store, account_id=OWNER_ACCOUNT_ID))
    if had_one:
        assert art.files[art.sprites['pilot']][0] == kept_picture and book(art)[:2] == (['pilot'], [])
    v, art = animate(store, 'b2', art)
    assert v.queued() and art.motions['pilot'] and 'character_unread' not in art.report['video']
    t, art = draw(store, 'b3', CAST[:1])
    assert not t.calls and book(art)[0] == ['pilot']


def test_the_video_step_reads_the_library_again_before_it_asks(monkeypatch):
    seen = []
    monkeypatch.setattr(GA, 'reread_characters', lambda art, characters: seen.append(characters))
    monkeypatch.setattr(GM, 'draw_videos', lambda *a, **k: seen.append('videos'))
    state = state_of(GA.ArtResult(english='a game'))
    state.art_plan = types.SimpleNamespace(video=object(), characters='the library', photo=None, consent=None)
    B._ensure_videos(state)
    assert seen[:2] == ['the library', 'videos']


def state_of(art):
    state = B.FreeState(build_id='b2')
    state.art, state.code = art, ''
    return state


def test_each_account_has_its_own_library():
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    t = Transport()
    art = GA.ArtResult(english='a space courier game')
    GA.draw_sprites(provider(t, store=store), art, build_id='b2', sprites=CAST[:1], reference='off', characters=Characters(store, account_id='usr_other'))
    assert len(t.calls) == 1 and [k for k in saved(store) if k.startswith('tenants/usr_other/character-library/')]
    studio = GV.open_studio('b2', env=VIDEO_ENV, journal=GV.budget_journal(Durable(), build_id='b2', env=VIDEO_ENV, picture_cap=40), artifact_store=store, account_id='usr_other')
    assert studio.library.root == 'tenants/usr_other/motion-library/v1/'


def test_the_consent_names_video_generation_by_an_external_provider():
    text_ = GA.consent_text(OWNER_ACCOUNT_ID)
    assert 'external video generation provider' in text_ and 'video clips' in text_


@pytest.mark.parametrize('where', ['provider', 'library keep', 'library read'])
def test_no_storage_message_reaches_the_files_of_the_game(where, monkeypatch):
    said = 'https://acct.r2.cloudflarestorage.com/bucket/tenants/' + OWNER_ACCOUNT_ID
    store = MemoryArtifactStore()
    _, art = draw(store, 'b1', CAST[:1])

    class Down(MemoryArtifactStore):
        def get_bytes(self, key):
            if where == 'library read' and 'motion-library' in key:
                raise OSError(said)
            return super().get_bytes(key)

        def put_bytes(self, key, data, *a, **k):
            if where == 'library keep' and 'motion-library' in key:
                raise OSError(said)
            return super().put_bytes(key, data, *a, **k)
    if where == 'provider':
        def broken(*a, **k):
            raise ClientError({'Error': {'Code': 'AccessDenied', 'Message': said}}, 'PutObject')
        monkeypatch.setattr(GM, 'make_clip', broken)
    _, art = animate(Down(), 'b1', art)
    state = state_of(art)
    text_ = json.dumps(B.art_file(state)) + json.dumps(GA.public_report(art.report))
    assert ('OSError' in text_ or 'ClientError' in text_) and 'cloudflarestorage' not in text_ and OWNER_ACCOUNT_ID not in text_


def photo_game():
    art = GA.ArtResult(english='a space courier game')
    art.hero, art.report['roles'] = 'assets/148ai-hero-1.png', []
    art.files[art.hero] = (cartoon(), 'image/png')
    return art


def videos(store, art, monkeypatch, consent):
    asked, real = {}, GM.make_clip

    def spy(studio, **kw):
        asked.setdefault(kw['role'].split('-')[0], []).append((kw['shows_person'], kw['consent']))
        return real(studio, **kw)
    monkeypatch.setattr(GM, 'make_clip', spy)
    journal = GV.budget_journal(Durable(), build_id='b1', env=VIDEO_ENV, picture_cap=40)
    studio = GV.open_studio('b1', env=VIDEO_ENV, journal=journal, artifact_store=store, urlopen=Venice().urlopen, sleep=lambda s: None, account_id=OWNER_ACCOUNT_ID)
    GM.draw_videos(studio, art, looks={'drone': 'a small red drone'}, shows_person=lambda r, k: k == 'hero', consent=consent, chars_limit=50_000_000)
    monkeypatch.setattr(GM, 'make_clip', real)
    return asked


@pytest.mark.parametrize('record', ['shows the person', 'no record to read'])
def test_a_picture_read_back_after_the_photo_was_rejected_is_in_no_library(record, monkeypatch):
    store, journal, t = MemoryArtifactStore(), Durable(), Transport()
    prov = provider(t, store=store, journal=journal)
    GA.draw_sprites(prov, photo_game(), build_id='b1', sprites=CAST[1:2], reference='player' if record == 'shows the person' else 'off', consent=CONSENT,
                    characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
    for name in [k for k in store.objects if 'library' in k]:
        del store.objects[name]
    if record == 'no record to read':
        monkeypatch.delattr(type(prov), 'drawn_without_person')
    art = GA.ArtResult(english='a space courier game')          # the same build again, the hero was rejected: no photo now
    GA.draw_sprites(prov, art, build_id='b1', sprites=CAST[1:2], reference='player', characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
    assert len(t.calls) == 1 and art.sprites['drone'] and art.report['roles'][-1]['from_photo'] is True
    assert not [k for k in store.objects if '-library/' in k]
    asked = videos(store, art, monkeypatch, None)
    assert asked['drone'] and all(p and c is None for p, c in asked['drone'])          # it shows the person and nobody consented today:
    assert not art.motions.get('drone') and not [k for k in store.objects if '-library/' in k]          # nothing is sent


def test_a_picture_read_back_whose_request_sent_no_person_is_kept():
    store, journal, t = MemoryArtifactStore(), Durable(), Transport()
    prov = provider(t, store=store, journal=journal)
    GA.draw_sprites(prov, GA.ArtResult(english='a space courier game'), build_id='b1', sprites=CAST[1:2], reference='off')
    art = GA.ArtResult(english='a space courier game')
    GA.draw_sprites(prov, art, build_id='b1', sprites=CAST[1:2], reference='off', characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
    assert len(t.calls) == 1 and 'from_photo' not in art.report['roles'][-1]
    # a picture already asked by this build is received, not looked up
    art = GA.ArtResult(english='a space courier game', report={'roles': []})
    GA.draw_sprites(provider(Transport(), store=store), art, build_id='b9', sprites=CAST[1:2], reference='off', characters=Characters(store, account_id=OWNER_ACCOUNT_ID))
    assert book(art)[1] == ['drone'] or book(art)[0] == ['drone']


def test_a_hero_sprite_that_may_show_the_person_is_no_reference():
    store, t = MemoryArtifactStore(), Transport()
    art = GA.ArtResult(english='a space courier game', report={'roles': [{'role': 'pilot', 'kind': 'hero', 'source': 'google', 'from_photo': True}]})
    art.files['p.png'], art.sprites['pilot'] = (opaque('orange', (80, 80)), 'image/png'), 'p.png'
    art.decided.add('pilot')
    GA.draw_sprites(provider(t, store=store), art, build_id='b1', sprites=CAST[1:2], reference='player')
    assert len(t.calls) == 1 and len(t.calls[0]['body']['contents'][0]['parts']) == 1


@pytest.mark.parametrize('reference', ['player', 'off'])
def test_the_video_request_says_who_shows_the_person_with_the_video_consent_first(reference, monkeypatch):
    store, t = MemoryArtifactStore(), Transport()
    art = photo_game()
    GA.draw_sprites(provider(t, store=store), art, build_id='b1', sprites=CAST[1:2], reference=reference, consent=CONSENT)
    art.stages = []
    asked = videos(store, art, monkeypatch, CONSENT)
    of_photo = reference == 'player'
    assert {p for p, _ in asked['drone']} == {of_photo} and {p for p, _ in asked['hero']} == {True}
    said = asked['hero'][0][1]
    assert said.startswith(GM.VIDEO_CONSENT) and said.endswith(CONSENT) and OWNER_ACCOUNT_ID in said[:300] and 'external video generation provider' in said[:300]
    kept = [json.loads(v)['consent'] for k, v in store.objects.items() if 'venice-video' in k and '/request-' in k]
    assert any(c and c.startswith(GM.VIDEO_CONSENT) for c in kept)


def test_a_moving_background_is_not_taken_for_a_picture_of_the_person(monkeypatch):
    store = MemoryArtifactStore()
    art = photo_game()
    art.files['s.png'], art.stages = (opaque('navy', (320, 180)), 'image/png'), ['s.png']
    asked = []

    def spy(studio, **kw):
        asked.append((kw['role'], kw['shows_person']))
        raise GV.VideoError('failed', 'not needed')
    monkeypatch.setattr(GM, 'make_clip', spy)
    env = {**VIDEO_ENV, 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video', 'GEMINI_API_KEY': 'k'}
    studio = GV.open_studio('b1', env=env, journal=GV.budget_journal(Durable(), build_id='b1', env=env, picture_cap=40), artifact_store=store, account_id=OWNER_ACCOUNT_ID)
    GM.draw_videos(studio, art, looks={}, shows_person=lambda r, k: k == 'hero', consent=CONSENT, backgrounds=['clouds'], chars_limit=50_000_000)
    assert [p for r, p in asked if r.startswith('stage')] == [False]


def test_a_library_read_later_does_not_keep_a_picture_that_may_show_the_person(monkeypatch):
    monkeypatch.setattr(GA, 'LIBRARY_RETRY_S', (0, 0))
    store = Flaky()
    store.failures = 3
    _, art = draw(store, 'b1', CAST[:1])
    art.report['roles'][-1]['from_photo'] = True
    GA.reread_characters(art, Characters(store, account_id=OWNER_ACCOUNT_ID))
    assert not saved(store)
