"""Saved character drawings (the owner 2026-12-27: "שמירת ציור הדמות, תעשה, נתחיל לייצר דמויות ונשמור אותם במאגר"). The real sprite step, Google image
provider, journal and object store, then the real video step over the same pictures; only the HTTP transports and the cutting of a clip are faked.
What this cannot prove: that the model names and describes a character in the same words in another build (only the same words are the same character)."""
import types

import pytest

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.game_motion_library import Characters
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests import test_game_free_art as FA
from tests.test_game_free_sprites import CONSENT, PHOTO, Durable, Transport, opaque, provider
from tests.test_game_motion_library import cut          # noqa: F401 -- the autouse fixture: the clip of the fake is no figure on green
from tests.test_venice_video import ENV as VIDEO_ENV, Venice

CAST = [{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot in an orange suit'}, {'role': 'drone', 'kind': 'enemy', 'look': 'a small red drone'},
        {'role': 'coin', 'kind': 'collectible', 'look': 'a gold coin'}]


def draw(store, build_id, sprites=CAST, *, look=None, transport=None, library=True):
    t = transport or Transport()
    art = GA.ArtResult(look=look, english='a space courier game')
    GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=sprites, reference='off', characters=Characters(store) if library else None)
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
    assert [e['role'] for e in errors] == ['pilot', 'drone'] and all(e['unread'] and 'storage is down' in e['reason'] for e in errors)
    v, art = animate(store, 'b2', art)
    assert not v.queued() and art.report['video']['character_unread']['roles'] == ['drone', 'pilot']


def test_no_drawing_made_from_a_photo_is_kept():
    """The photo's consent covers drawing the person for this game, not keeping the drawing: neither the hero of the photo nor a cast drawn around it."""
    store = MemoryArtifactStore()
    for build_id in ('b1', 'b2'):          # the same photo again: drawn again
        t = Transport()
        art = GA.generate(provider(t, store=store), build_id=build_id, description='a space courier game', translate=lambda s: s, photo=PHOTO, consent=CONSENT)
        GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=CAST[1:2], reference='player', consent=CONSENT, characters=Characters(store))
        assert art.hero and len(t.calls) == 2 + GA.STAGES and not saved(store) and 'character_library' not in art.report, build_id


def test_a_cast_drawn_around_another_hero_drawing_is_drawn_anew():
    store = MemoryArtifactStore()
    for build_id, colour, reused in (('b1', 'orange', []), ('b2', 'orange', ['drone']), ('b3', 'purple', [])):
        t = Transport()
        art = GA.ArtResult(english='a space courier game', report={'roles': [{'role': 'pilot', 'kind': 'hero', 'source': 'google'}]})
        art.files['p.png'], art.sprites['pilot'] = (opaque(colour, (80, 80)), 'image/png'), 'p.png'
        art.decided.add('pilot')
        GA.draw_sprites(provider(t, store=store), art, build_id=build_id, sprites=CAST[1:2], reference='player', consent=CONSENT, characters=Characters(store))
        assert book(art)[0] == reused and len(t.calls) == 1 - len(reused), build_id


def animate(store, build_id, art):
    v = Venice()
    journal = GV.budget_journal(Durable(), build_id=build_id, env=VIDEO_ENV, picture_cap=40)
    studio = GV.open_studio(build_id, env=VIDEO_ENV, journal=journal, artifact_store=store, urlopen=v.urlopen, sleep=lambda s: None)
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
    from omni_prod.game_free import builder as B
    store = MemoryArtifactStore()
    draw(store, 'b1', CAST[:1])
    _, art = draw(store, 'b2', CAST[:2])
    state = B.FreeState(build_id='b2')
    state.art, state.code = art, ''
    assert B.art_file(state)['character_library']['reused'][0]['role'] == 'pilot' and B.art_file(state)['character_library']['drawn'] == ['drone']
