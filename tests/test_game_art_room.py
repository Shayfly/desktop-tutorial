"""The room of a free game's files (OMNI_GAME_REPO_CHARS, game_free/flag.repo_chars): one ceiling for the pictures, the clips and every patch.
The real builder, engine, apply_patch, the real sandbox request (only the network is a double), the real zip package and its reopening. The pictures
and the clip strips are padded to the largest size the platform carries (bytes after the image, which its readers ignore); the background loops are
really encoded from noise, near their own ceiling. No model call, no Google call, no money. Mutations: tests/negative_controls/game_free_motion.json."""
import dataclasses
import io
import json
import types

import pytest
from PIL import Image

from omni_prod import game_motion as GM
from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from omni_prod.repository_assets import decode
from omni_prod.sandbox_request_policy import validate_snapshot
from omni_prod.workspace import PostgresProjectWorkspace as Workspace
from tests.test_game_free_edit import CHANGED, MINIMAL, Gateway, answer
from tests.test_game_free_sprites import Durable, Transport, provider
from tests.test_game_motion import FakeVideo, mp4_of, scene
from tests.test_game_moves import get_down_and_up
from tests.test_game_repo_size import _Runner

FLAG = 'OMNI_GAME_REPO_CHARS'
ROLES = ([(f'foe{i}', 'enemy') for i in range(5)] + [(f'boss{i}', 'boss') for i in range(3)])          # 5 x 3 + 3 x 5 motions, and the hero's 7: 37
# The approved hero is a photo of a person, so it gets the person's base set (11 motions, not the 7 of a kind), and every rival and boss stands in video too: 54 clips with the stages, where the names below say 42.
OTHERS = 26                                                                                            # 34 sprites + 5 stages + the approved hero = 40


def padded(data: bytes, size: int) -> bytes:
    assert len(data) <= size
    return data + b'\0' * (size - len(data))


def hero_on_green() -> bytes:
    im = Image.new('RGB', (300, 400), (0, 255, 0))
    im.paste((200, 40, 40), (100, 60, 200, 360))
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()


@pytest.fixture(scope='module')
def videos():
    """Cut once for the whole file: the strips by motion, one real loop of a noisy background."""
    fake = FakeVideo()
    frames = []
    for i in range(24):
        frame = scene(i, 24).convert('RGB')
        frame.paste(Image.effect_noise((200, 200), 60).convert('RGB'), (0, 0))          # new noise every frame: the encoder cannot shrink it
        frames.append(frame)
    fake._loop = mp4_of(frames + [frames[0]])
    return fake, {}


@pytest.fixture
def full_size(monkeypatch, videos):
    """Every picture and every strip at its ceiling."""
    fake, strips = videos
    fake.calls = []
    fit, fit_png, motion = GA._fit, GA._fit_png, GM.make_motion

    def big(data, mime, *, label):
        data, mime = fit(data, mime, label=label)
        return padded(data, GA.MAX_IMAGE_BYTES), mime

    def big_png(data, label, *, sides=(768, 640, 512, 384), max_bytes=GA.MAX_IMAGE_BYTES):
        data, mime = fit_png(data, label, sides=sides, max_bytes=max_bytes)
        return padded(data, max_bytes), mime

    def cut(data, *, role, motion: str, loop, in_place, base=None):
        if motion not in strips:
            strips[motion] = real(data, role=role, motion=motion, loop=loop, in_place=in_place)
        made = strips[motion]
        return dataclasses.replace(made, strip=padded(made.strip, GM.STRIP_MAX_BYTES), report={**made.report, 'role': role})
    real = motion
    monkeypatch.setattr(GA, '_fit', big)
    monkeypatch.setattr(GA, '_fit_png', big_png)
    monkeypatch.setattr(GM, 'make_motion', cut)
    getting_up = get_down_and_up()

    def clip(studio, *, role, **kw):          # a get-up clip that never shows the body down is refused: give it one that does
        made = fake(studio, role=role, **kw)
        if role.endswith('get-up'):
            made.data = getting_up
        return made
    monkeypatch.setattr(GM, 'make_clip', clip)
    monkeypatch.delenv(FLAG, raising=False)
    return fake


def the_answer(code=MINIMAL, others=OTHERS, extra=()):
    sprites = [{'role': r, 'kind': k, 'look': r} for r, k in ROLES] + [{'role': f'item{i}', 'kind': 'collectible', 'look': 'a coin'} for i in range(others)]
    sprites += [{'role': r, 'kind': k, 'look': r} for r, k in extra]
    return {**answer(code), 'sprites': sprites, 'backgrounds': ['a flag waves'] * 5}


def build(*answers, failures=0, journal=None, store=None):
    """The owner's free game through the engine; returns (engine, result, transport, runner)."""
    transport, runner = Transport(), _Runner(failures)
    plan = GA.ArtPlan(provider(transport, journal=journal, store=store), lambda x: x, video='studio', video_consent='agreed on the screen: drawing and clips', ready_hero=(padded(hero_on_green(), GA.MAX_IMAGE_BYTES), 'image/png'))
    sandbox = RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://runner', 'x' * 32), urlopen=runner)
    engine = B.free_game_engine(Gateway(*answers), build_id='bld_1', owner=True, sandbox=sandbox, art_plan=plan,
                                verification=lambda attach: attach(types.SimpleNamespace()))
    return engine, engine.build('a space courier game'), transport, runner


def packaged_and_reopened(repository: dict) -> dict:
    """The version as the workspace stores it, read back; every carried file decoded (its digest and its kind are checked there)."""
    reopened = Workspace._unzip_repo(None, Workspace._zip_repo(None, dict(repository)))
    assert reopened == repository
    validate_snapshot(reopened)
    for path, content in reopened.items():
        if content.startswith('148ai-binary:'):
            decode(path, content)
    return reopened


def carried(repository, prefix):
    return [p for p in repository if p.startswith(prefix)]


def pictures(repository):
    return [p for p in repository if p.startswith(('assets/148ai-sprite-', 'assets/148ai-stage-', 'assets/148ai-hero-'))]


def clips(repository):
    return carried(repository, 'assets/148ai-motion-') + carried(repository, 'assets/148ai-live-')


def test_40_full_pictures_and_42_full_clips_are_bought_built_packaged_and_reopened(full_size):
    engine, result, transport, _ = build(the_answer())
    assert result.status == 'ready'
    repository = packaged_and_reopened(result.repository)
    assert len(pictures(repository)) == GA.MAX_IMAGES == 40 and len(transport.calls) == 39          # the approved hero is not asked again
    assert len(full_size.calls) == 54 and len(clips(repository)) == 54
    assert 16_000_000 < sum(map(len, repository.values())) <= 20_000_000
    assert 'size_cut' not in engine.game_state.art.report


def test_20_pictures_at_20_million_get_all_42_clips(full_size):
    engine, result, _, _ = build(the_answer(others=6))
    repository = packaged_and_reopened(result.repository)
    assert result.status == 'ready' and len(pictures(repository)) == 20 and len(clips(repository)) == 54


def test_at_8_million_no_picture_is_bought_that_the_build_would_refuse(full_size, monkeypatch, caplog):
    """The flag off: the same game at the ceiling of every account. Who matters most is kept, the rest is not asked, and it is said."""
    monkeypatch.setenv(FLAG, 'off')
    engine, result, transport, runner = build(the_answer(), the_answer(CHANGED, extra=[('newfoe', 'enemy')]), failures=1)          # a repair round that names one more
    assert result.status == 'ready' and result.repair_rounds == 1
    repository = packaged_and_reopened(result.repository)
    assert sum(map(len, repository.values())) <= 8_000_000
    art = engine.game_state.art.report
    cut = {x['role'] for x in art['size_cut']}
    assert len(transport.calls) == len(pictures(repository)) - 1 and len(transport.calls) + len(cut) == 40          # every one asked is in the game
    assert {r for r, _ in ROLES} <= set(B.art_paths(repository)['sprites']) and 'newfoe' in cut and all(c.startswith(('item', 'newfoe')) for c in cut), cut
    written = json.loads(repository['.omni/art.json'])
    assert {r['role'] for r in written['roles'] if 'no room left' in str(r.get('reason'))} == cut
    assert 'no room left' in B._art_warning(engine.game_state) and 'GAME_ART_SIZE_CUT' in caplog.text
    assert not full_size.calls and written['video']['not_asked']          # nothing is left for a clip: none is bought, and that is said too


def test_the_customers_own_pictures_are_counted(full_size):
    state = B.FreeState(build_id='b', owner=True, photos=((hero_on_green(), 'image/png', 'a boy'),))
    assert B._picture_room(state) == 20_000_000 - GM.RESERVE_CHARS - B._photo_chars(state) < 20_000_000 - GM.RESERVE_CHARS


def test_a_picture_already_paid_for_is_never_refused_for_size():
    art = GA.ArtResult(char_room=10)
    paid = types.SimpleNamespace(journal=types.SimpleNamespace(keys_with_prefix=lambda prefix: {prefix + 'sprite-bat:1'}))
    assert GA._book_room(art, paid, 'b1', 'sprite-bat', GA.chars_of(GA.MAX_SPRITE_BYTES)) is True
    assert GA._book_room(art, paid, 'b1', 'sprite-cat', GA.chars_of(GA.MAX_SPRITE_BYTES)) is False


def test_a_walk_is_cut_whole_and_a_sheet_that_does_not_fit_is_not_asked():
    transport = Transport()
    art = GA.ArtResult(char_room=GA.chars_of(GA.MAX_SPRITE_BYTES) * 2)          # room for two pictures
    GA.draw_sprites(provider(transport), art, build_id='b1', sprites=[{'role': 'pilot', 'kind': 'hero', 'look': 'a pilot'}, {'role': 'pilot-walk-a', 'kind': 'pose', 'look': 'a step'},
                                                                      {'role': 'pilot-walk-b', 'kind': 'pose', 'look': 'a step'}])
    assert len(transport.calls) == 1 and set(art.sprites) == {'pilot'} and {c['role'] for c in art.report['size_cut']} == {'pilot-walk-a', 'pilot-walk-b'}
    GA.draw_sheets(provider(transport), art, build_id='b1')
    assert len(transport.calls) == 1 and len(art.report['sheets_failed']) == 2 and all('no room left' in f['reason'] for f in art.report['sheets_failed'])


def test_a_build_that_starts_again_keeps_the_pictures_it_paid_for_and_buys_none_again(full_size):
    """The worker died and the build starts again from the spec checkpoint: the same build, the same journal and store."""
    journal, store = Durable(), MemoryArtifactStore()
    first_engine, first, sent, _ = build(the_answer(), journal=journal, store=store)
    assert len(sent.calls) == 39 and len(clips(first.repository)) == 54
    again_engine, again, resent, _ = build(the_answer(), journal=journal, store=store)
    assert again.status == 'ready' and resent.calls == []          # zero re-buys
    assert sorted(pictures(again.repository)) == sorted(pictures(first.repository)) and len(clips(again.repository)) == 54
    assert not again_engine.game_state.dropped


def test_a_game_built_over_the_ceiling_can_still_be_edited(full_size, monkeypatch):
    from omni_prod.game_free import edit as E
    _, result, _, _ = build(the_answer())
    size = sum(map(len, result.repository.values()))
    assert size > 8_000_000
    monkeypatch.setenv(FLAG, 'off')
    seen = []
    monkeypatch.setattr(E.AutonomousProductEngine, 'build', lambda self, prompt: seen.append(self.max_repo_chars) or (_ for _ in ()).throw(Stop()))
    engine = E.FreeGameEditEngine(Gateway(), modification_id='m1', verification=lambda attach: types.SimpleNamespace(), owner=True,
                                  quality_fn=None, security_fn=None, rights_engine=None)
    with pytest.raises(Stop):
        engine.propose(spec=types.SimpleNamespace(summary='a game'), repository=dict(result.repository), followup='make it faster')
    assert seen == [size + GM.RESERVE_CHARS]


class Stop(Exception):
    pass
