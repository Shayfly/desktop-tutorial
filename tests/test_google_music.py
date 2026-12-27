"""Google music for games (the owner 2026-12-22). The real provider, journal, registry, cutter, encoder (ffmpeg) and sample script, over real HTTP to
the local server of tests/test_google_video.py, answering as Google's notebook Get_started_Lyria.ipynb says. No live call, no spend.
What this cannot prove: that the live service answers the same way, how Google's music sounds, or how a browser plays the loop."""
import base64
import functools
import io
import json
import re
import shutil
import struct
import wave
from decimal import Decimal
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pytest

from omni_prod import game_audio as A
from omni_prod import game_music as M
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.capabilities import CapabilityRequirement
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers import google_music as P
from omni_prod.providers.image_provider import BuildBudgetJournal, SubmissionCapReached
from tests.test_game_free_art import OWNER, Durable
from tests.test_google_video import KEY, Google, clip, desk, known_runs, one_run
from tests.test_google_video import ENV as VIDEO_ENV
from tests.test_media_provider_layer import assert_media_contract

ROOT = Path(__file__).resolve().parents[1]
ENV = {**VIDEO_ENV, 'OMNI_MEDIA_PROVIDER_SONG': 'google_music', 'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': 'true'}
BRIEF = M.Brief('orchestral', 'heroic', 'D minor', 120)


@pytest.fixture(autouse=True)
def ffmpeg(tmp_path_factory, monkeypatch):
    """The machine's own ffmpeg, or the one of the test package: CI has none, and nothing here is skipped for it."""
    if not shutil.which('ffmpeg'):
        folder = tmp_path_factory.mktemp('bin')
        (folder / 'ffmpeg').symlink_to(imageio_ffmpeg.get_ffmpeg_exe())
        monkeypatch.setenv('PATH', str(folder), prepend=':')


def wav(x, rate=A.RATE):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
    return out.getvalue()


def tune(seconds=45, bpm=120):
    """A melody of 16 beats that comes round again and again."""
    beat = 60 / bpm
    t = np.arange(int(seconds * A.RATE)) / A.RATE
    at = (t / beat) % 1
    notes = np.random.default_rng(1).choice([220, 247, 262, 294, 330, 392, 440], 16)[(t / beat).astype(int) % 16]
    y = 0.4 * np.exp(-4 * at) * np.sin(2 * np.pi * notes * at * beat)
    return np.stack([y, y], 1).astype(np.float32)


def rising(seconds=45):
    t = np.arange(seconds * A.RATE) / A.RATE
    y = 0.5 * np.sin(2 * np.pi * (100 * t + 4000 / seconds / 2 * t * t))
    return np.stack([y, y], 1).astype(np.float32)


def sheet():
    """Four sounds with two seconds of silence between them, and silence to the end."""
    x = np.zeros((20 * A.RATE, 2), np.float32)
    for start, length, hz in ((0.5, 0.2, 150), (3, 0.3, 400), (6, 0.4, 900), (9, 1.5, 300)):
        a, n = int(start * A.RATE), int(length * A.RATE)
        x[a:a + n] = 0.5 * np.sin(2 * np.pi * hz * np.arange(n) / A.RATE)[:, None]
    return x


TUNE, RISING, SHEET = wav(tune()), wav(rising()), wav(sheet())


@functools.cache
def played(bpm):
    return TUNE if bpm == 120 else wav(tune(bpm=bpm))


class Songs(Google):
    """Answers with the sound that was asked for, at the tempo that was asked for. `song` = what every piece of music sounds like instead."""
    song, fixed, broken = None, None, ()          # broken: what the first answers hold instead

    @property
    def steps(self):
        if self.fixed is not None:
            return self.fixed
        if self.broken:
            return audio(self.broken.pop(0))
        prompt = self.paid()[int(self.seen[-1][1].rpartition('-')[2]) - 1][2]['input']
        return audio(SHEET if prompt.startswith('Four single') else self.song or played(int((re.search(r'(\d+) BPM', prompt) or [0, 120])[1])))

    @steps.setter
    def steps(self, value):
        self.fixed = value


def audio(data):
    return [{'type': 'thought', 'content': []}, {'type': 'model_output', 'content': [
        {'type': 'text', 'text': 'a caption'}, {'type': 'audio', 'mime_type': 'audio/wav', 'data': base64.b64encode(data).decode()}]}]


@pytest.fixture
def google():
    g = Songs()
    yield g
    g.server.shutdown()
    g.server.server_close()


def band(google, *, inner=None, store=None, build='b1', cap=GV.MAX_BUILD_USD, env=ENV):
    journal = GV.budget_journal(inner if inner is not None else Durable(), build_id=build, env=env, picture_cap=40, cap_usd=cap)
    return M.open_band(build, env=env, journal=journal, artifact_store=store if store is not None else MemoryArtifactStore(), urlopen=google.urlopen, sleep=lambda s: None)


def piece(b, role='play', brief=BRIEF):
    return M.make_piece(b, role=role, brief=brief)


def requirement(**constraints):
    return CapabilityRequirement(id='r', key=P.CAPABILITY, purpose='t', required=False, constraints=constraints)


# ---- what is sent and what comes back ---------------------------------------------------------------------------------------------
def test_one_piece_is_asked_as_google_documents_it_and_comes_back_whole(google):
    google.statuses = ['queued', 'in_progress', 'completed']
    p = piece(band(google))
    (_, _, body, key), = google.paid()
    assert key == KEY and set(body) == {'model', 'store', 'background', 'input', 'response_format'}
    assert (body['model'], body['background'], body['store']) == ('lyria-4', True, True)
    assert body['response_format'] == {'type': 'audio', 'mime_type': 'audio/wav'}
    assert body['input'].endswith('\nInstrumental only, no vocals.') and '120 BPM' in body['input'] and 'D minor' in body['input'] and 'orchestra' in body['input']
    assert (p.original, p.original_seconds, p.quoted_usd, p.price_verified, p.request_id, p.reused) == (TUNE, 45.0, Decimal('0.10'), False, 'int-1', False)
    assert p.sound.loop_end and p.sound.data[:4] != b'RIFF' and len(p.sound.data) < len(TUNE) / 20


def test_a_piece_that_came_inside_the_first_answer_is_kept_at_once(google):
    google.posts = [(200, {'id': 'int-1', 'status': 'completed', 'steps': audio(TUNE)})]
    google.steps = []                                       # asked later, Google has it no more
    inner, store = Durable(), MemoryArtifactStore()
    assert piece(band(google, inner=inner, store=store)).original == TUNE
    assert piece(band(google, inner=inner, store=store)).original == TUNE and len(google.paid()) == 1


def test_the_contract_of_every_media_provider_holds_for_music(google):
    assert_media_contract(band(google).provider, 'song', key='b1:game-music:k1', constraints={'prompt': 'calm piano'})
    assert len(google.paid()) == 1


def test_every_role_and_every_choice_writes_a_request_the_provider_takes(google):
    provider = band(google).provider
    for genre in M.GENRES:
        for role in M.ROLES:
            text = M.description(role, M.Brief(genre, 'calm', 'C major', 100))
            assert provider.quote(requirement(prompt=text)).maximum_cost_usd == Decimal('0.10')
            assert ('no fade' in text) is M.ROLES[role][2]              # what plays round and round has no ending
    assert [M.tempo(r, M.Brief('rock', 'calm', 'C major', 180)) for r in ('menu', 'play', 'boss')] == [153, 180, 190]
    assert google.seen == []


@pytest.mark.parametrize('bad', [('orchestral like Zelda', 'heroic', 'D minor', 120), ('rock', 'in the style of Queen', 'D minor', 120), ('rock', 'heroic', 'H minor', 120),
                                 ('rock', 'heroic', 'D minor', 300), ('rock', 'heroic', 'D minor', '120'), ('rock', 'heroic', 'D minor', True)],
                         ids=['genre', 'mood', 'key', 'fast', 'text', 'yes'])
def test_a_build_can_only_choose_and_never_add_a_word(bad):
    with pytest.raises(ValueError, match='of the music must be one of|the tempo is'):
        M.Brief(*bad)


@pytest.mark.parametrize('text', ['a march in the style of a famous composer', 'sounds like an old game', 'Theme from a film', 'inspired by a band', 'sing these lyrics: la',
                                  'שיר בסגנון של זמר', '', 'x' * 5000], ids=['style', 'like', 'theme', 'inspired', 'words', 'hebrew', 'empty', 'long'])
def test_a_text_that_points_at_someones_work_is_refused_by_the_provider_as_well(google, text):
    with pytest.raises(GV.VideoError) as e:
        M.buy(band(google), role='play', prompt=text)
    assert e.value.code == 'input' and google.seen == []


def test_an_unknown_role_and_a_build_without_music_ask_nothing(google):
    for b, role in ((band(google), 'credits'), (None, 'play')):
        with pytest.raises(GV.VideoError) as e:
            piece(b, role)
        assert e.value.code == 'input'
    assert google.seen == []


# ---- money ------------------------------------------------------------------------------------------------------------------------
def test_a_role_is_paid_once_even_with_another_brief(google):
    inner, store = Durable(), MemoryArtifactStore()
    first = piece(band(google, inner=inner, store=store))
    again = piece(band(google, inner=inner, store=store), brief=M.Brief('jazz', 'calm', 'C major', 120))
    faster = piece(band(google, inner=inner, store=store), brief=M.Brief('jazz', 'calm', 'C major', 150))
    assert faster.sound == first.sound                     # cut at the tempo it was made at
    assert len(google.paid()) == 1 and (again.original, again.reused, again.quoted_usd, again.request_id) == (first.original, True, Decimal('0.10'), first.request_id)


@pytest.mark.parametrize('kept', [True, False], ids=['its own record', 'the request file'])
def test_the_tempo_that_was_paid_for_is_read_from_what_was_kept(google, monkeypatch, kept):
    store, inner, used = MemoryArtifactStore(), Durable(), []
    whole = store.put_bytes
    monkeypatch.setattr(store, 'put_bytes', lambda name, data, **k: whole(name, data, **k) if kept or not name.endswith('asked.json') else (_ for _ in ()).throw(OSError('down')))
    b = band(google, inner=inner, store=store)
    piece(b)
    monkeypatch.setattr(M, 'tempo', lambda role, brief: used.append(role) or 120)          # what is used when nothing was kept
    text = b.provider.asked(GV.music_prefix('b1') + 'play', requirement(prompt=google.paid()[0][2]['input'].removesuffix('\nInstrumental only, no vocals.')))
    assert 'exactly 120 BPM' in text and used == []
    other = b.provider.asked(GV.music_prefix('b1') + 'play', requirement(prompt='calm piano'))
    assert other == (text if kept else None)                # never the tempo of a request that was not the paid one


def test_the_id_of_a_paid_piece_is_recorded_before_anything_is_stored(google):
    key, seen = GV.music_prefix('b1') + 'play', []

    class Store(MemoryArtifactStore):
        def put_bytes(self, name, data, **k):
            if 'request-' not in name:
                row = b.provider.journal.find(key)
                seen.append(row and row.provider_task_id)
            return super().put_bytes(name, data, **k)
    b = band(google, store=Store())
    piece(b)
    assert seen and set(seen) == {'int-1'}


def test_an_answer_that_does_not_say_whether_it_was_paid_is_never_sent_again(google):
    inner, google.posts = Durable(), [(500, {'error': {'code': 500, 'message': 'internal'}})]
    for _ in range(2):
        with pytest.raises(GV.VideoError) as e:
            piece(band(google, inner=inner))
        assert e.value.code == 'unknown_outcome'
    assert len(google.paid()) == 1 and band(google, inner=inner).provider.journal.spent_usd() == Decimal('0.10')


def test_pictures_video_and_music_share_one_cap_and_nothing_is_sent_over_it(google):
    inner = Durable()
    b = band(google, inner=inner, cap=Decimal('0.5'))
    piece(b)                                                                                # 0.10
    google.steps = None
    other = Google()
    try:
        clip(desk(other, inner=inner, cap=Decimal('0.5')))                                  # 0.33: 0.43
        journal = b.provider.journal
        assert journal.spent_usd() == Decimal('0.43')
        with pytest.raises(GV.VideoError, match='a piece of music at 0.10 USD would pass the 0.5 USD cap') as e:
            piece(b, 'boss')
        assert e.value.code == 'cap' and len(google.paid()) == 1
        journal.begin(f'{GA.art_prefix("b1")}p1', provider='g'), journal.begin(f'{GA.art_prefix("b1")}p2', provider='g')      # 2 x 0.0336: 0.4972
        with pytest.raises(SubmissionCapReached):
            journal.begin(f'{GA.art_prefix("b1")}p3', provider='g')
    finally:
        other.server.shutdown(), other.server.server_close()


def test_music_is_begun_only_with_its_price_and_only_under_the_build():
    j = GV.budget_journal(Durable(), build_id='b', env={}, picture_cap=1)
    with pytest.raises(ValueError, match='begin_priced'):
        j.begin('b:game-music:play', provider='g')
    with pytest.raises(ValueError, match='music prefix'):
        BuildBudgetJournal(Durable(), build_prefix='b:', picture_prefix='b:p:', picture_cap=1, picture_usd='0.1', video_prefix='b:v:', cap_usd='1', music_prefix='c:m:')


def test_an_unknown_price_makes_no_request_and_none_is_called_verified(google, monkeypatch):
    assert set(P.PRICES) == {'lyria-4'} and P.PRICES['lyria-4'].verified is False and P.PRICES['lyria-4'].source.startswith('https://') and P.PRICES['lyria-4'].read_at
    monkeypatch.setattr(P, 'PRICES', {})
    with pytest.raises(GV.VideoError) as e:
        piece(band(google))
    assert e.value.code == 'no_price' and google.seen == []


@pytest.mark.parametrize('switch', [{'OMNI_ZERO_COST_MODE': '1'}, {'OMNI_ALLOW_EXTERNAL_FALLBACK': '0'}])
def test_the_kill_switches_stop_the_request(google, switch):
    with pytest.raises(GV.VideoError) as e:
        piece(band(google, env={**ENV, **switch}))
    assert e.value.code == 'spend_disabled' and google.seen == []


# ---- who gets it ------------------------------------------------------------------------------------------------------------------
def test_the_flag_is_off_by_default_for_the_owner_only_and_needs_the_word_about_the_licence():
    assert M.music_mode({}) == 'off' and M.music_enabled(OWNER, {}) is False
    on = {'OMNI_GAME_MUSIC': 'owner', 'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': 'true'}
    assert M.music_enabled(OWNER, on) is True and M.music_enabled('usr_other', on) is False and M.music_enabled(None, on) is False
    with pytest.raises(ValueError, match='OMNI_GAME_MUSIC'):
        M.music_enabled('usr_other', {'OMNI_GAME_MUSIC': 'all'})
    for unread in ({}, {'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': 'false'}):
        with pytest.raises(RuntimeError, match='COMMERCIAL_USE'):
            M.music_enabled(OWNER, {'OMNI_GAME_MUSIC': 'owner', **unread})
    with pytest.raises(ValueError, match='COMMERCIAL_USE must be'):
        M.music_enabled(OWNER, {**on, 'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': 'yes'})


def test_without_the_word_about_the_licence_nothing_is_paid_and_only_the_sample_is_let_through(google):
    for word in ({'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': ''}, {'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE': 'false'}):
        with pytest.raises(RuntimeError, match='COMMERCIAL_USE=true'):
            piece(band(google, env={**ENV, **word}))
    assert google.seen == []
    users = [f for d in ('omni_prod', 'scripts', 'tools') for f in (ROOT / d).rglob('*.py') if 'sample_before_the_licence_word=' in f.read_text(encoding='utf-8')]
    assert users == [ROOT / 'scripts/google_music_sample.py']


def test_no_environment_file_turns_it_on_and_the_inventory_still_blocks_the_licence():
    text = (ROOT / 'infra/worker-host/write-env.sh').read_text(encoding='utf-8')
    assert 'OMNI_GAME_MUSIC' not in text and 'OMNI_GOOGLE_MUSIC' not in text
    from omni_prod.intelligence.inventory import INVENTORY
    entry, = [e for e in INVENTORY if e.adapter_implementation_path == 'omni_prod/providers/google_music.py']
    assert 'blocked until founder review' in repr(entry) and 'NOT_CONNECTED' in repr(entry)


# ---- the sound --------------------------------------------------------------------------------------------------------------------
def likeness(a, b):
    a, b = a.mean(axis=1), b.mean(axis=1)
    return float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))


def test_a_loop_is_whole_phrases_and_its_end_runs_into_its_beginning():
    s = A.make_loop(tune(), bpm=120)
    assert s.seconds == pytest.approx(16, abs=0.001) or s.seconds == pytest.approx(24, abs=0.001)
    x, start, length = A.decode(s.data), int(s.loop_start * A.RATE), round((s.loop_end - s.loop_start) * A.RATE)
    around = int(0.1 * A.RATE)                  # what is heard on both sides of the jump back is the same sound, also when a player starts it late or early
    assert likeness(x[start - around:start + around], x[start + length - around:start + length + around]) > 0.99
    assert np.abs(x[start + length] - x[start]).max() < 0.05
    assert len(s.data) / (len(x) / A.RATE) * 8 / 1000 == pytest.approx(A.KBPS, rel=0.05)


def hiss(seconds=45):
    return np.random.default_rng(0).normal(0, 0.1, (seconds * A.RATE, 2)).astype(np.float32)


def pads(bpm, seconds=45):
    """Held chords with a slow swell and light hats: one second of it looks like the next, only the whole piece tells where a phrase ends."""
    rng, beat, t = np.random.default_rng(1), 60 / bpm, np.arange(seconds * A.RATE) / A.RATE
    phase = 2 * np.pi * np.cumsum(np.array([147, 175, 131, 220])[(t / (4 * beat)).astype(int) % 4]) / A.RATE
    y = 0.15 * (1 + 0.3 * np.sin(2 * np.pi * 0.13 * t + 1)) * (np.sin(phase) + np.sin(1.5 * phase) + 0.5 * np.sin(2.01 * phase))
    y += 0.01 * rng.normal(size=len(t)) * np.exp(-15 * beat * ((t / beat * 2) % 1)) + 0.003 * rng.normal(size=len(t))
    return np.stack([y, y], 1).astype(np.float32)


@pytest.mark.parametrize('bpm', [72, 102, 170])
def test_a_loop_of_held_chords_does_not_slip_off_the_beat(bpm):
    s = A.make_loop(pads(bpm), bpm=bpm)
    phrase = 16 * 60 / bpm
    assert s.seconds == pytest.approx(round(s.seconds / phrase) * phrase, abs=0.02)


@pytest.mark.parametrize('sound', [lambda bpm: tune(bpm=bpm), pads], ids=['melody', 'chords'])
@pytest.mark.parametrize('real, asked', [(121, 120), (97, 100), (120, 116), (95, 100), (105, 100)])
def test_a_loop_keeps_the_beat_that_is_played_and_not_the_one_that_was_asked(sound, real, asked):
    beats = A.make_loop(sound(real), bpm=asked).seconds * real / 60
    assert beats == pytest.approx(round(beats / 16) * 16, abs=0.05) and beats > 15


@pytest.mark.parametrize('sound', [lambda: tune(bpm=120), lambda: pads(120), hiss], ids=['melody', 'chords', 'no beat'])
def test_a_piece_whose_beat_is_not_found_is_an_error_and_never_a_loop_off_the_beat(sound):
    with pytest.raises(A.AudioError, match='no clear beat within 15% of 102 BPM'):
        A.make_loop(sound(), bpm=102)


def quiet(seconds):
    return np.zeros((int(seconds * A.RATE), 2), np.float32)


def test_silence_is_never_a_loop():
    s = A.make_loop(np.concatenate((quiet(1.2), tune(20), quiet(25))), bpm=120)
    assert s.seconds == pytest.approx(16, abs=0.01) and np.abs(A.decode(s.data)[:A.RATE]).max() > 0.1
    with pytest.raises(A.AudioError, match='free of silence'):
        A.make_loop(np.concatenate((tune(14), quiet(3), tune(14))), bpm=120)


def test_what_never_comes_back_is_not_made_into_a_loop():
    with pytest.raises(A.AudioError, match='long enough'):
        A.make_loop(tune(6), bpm=120)
    with pytest.raises(A.AudioError, match='runs back into itself'):
        A.make_loop(rising(), bpm=102)           # it passes the bands of the spectrum at an even pace there, which looks like a beat


def test_a_click_is_a_named_failure_and_so_is_any_fault_of_the_cutter(google):
    click = quiet(20)
    click[5 * A.RATE:5 * A.RATE + A.RATE // 250] = 0.5
    for cut in (lambda x: A.make_loop(x, bpm=120), A.split_sounds):
        with pytest.raises(A.AudioError, match='too short for a loop|did not come apart'):
            cut(click)
    with pytest.raises(GV.VideoError, match='play: the sound could not be cut .ValueError: odd') as e:
        M.cut('play', TUNE, lambda x: (_ for _ in ()).throw(ValueError('odd')))
    assert e.value.code == 'unusable' and e.value.data == TUNE


def test_a_very_long_piece_is_looked_at_only_in_its_first_part():
    assert len(A.decode(wav(np.tile(tune(20), (6, 1))))) == A.MAX_SECONDS * A.RATE


def test_a_sting_starts_at_once_and_ends_in_silence():
    s = A.make_sting(np.concatenate((np.zeros((A.RATE, 2), np.float32), rising(20))))
    x = A.decode(s.data)
    assert s.seconds == A.STING_SECONDS and s.loop_end is None
    assert np.abs(x[:A.RATE // 10]).max() > 0.1 and np.abs(x[-A.RATE // 50:]).max() < 0.02


def test_single_sounds_are_cut_apart_and_one_long_sound_is_an_error():
    sounds = A.split_sounds(A.decode(SHEET))
    assert [s.seconds for s in sounds] == pytest.approx([0.2, 0.3, 0.4, 1.5], abs=0.03) and all(A.decode(s.data).any() for s in sounds)
    with pytest.raises(A.AudioError, match='did not come apart'):
        A.split_sounds(tune(5) + 0.1)


def test_the_pieces_of_a_game_are_about_as_loud_as_each_other():
    levels = [float(np.sqrt(np.mean(A.decode(A.make_loop(tune() * gain, bpm=120).data) ** 2))) for gain in (0.05, 1)]
    assert levels[0] == pytest.approx(levels[1], rel=0.05)


def test_silence_a_broken_file_and_a_missing_ffmpeg_are_named(monkeypatch):
    with pytest.raises(A.AudioError, match='no sound'):
        A.decode(wav(np.zeros((A.RATE, 2))))
    with pytest.raises(A.AudioError, match='ffmpeg: '):
        A.decode(b'<html>')
    monkeypatch.setenv('PATH', '/nowhere')
    with pytest.raises(A.AudioError, match='not installed'):
        A.decode(TUNE)


def test_without_ffmpeg_nothing_is_paid(google, monkeypatch):
    monkeypatch.setenv('PATH', '/nowhere')
    with pytest.raises(GV.VideoError) as e:
        piece(band(google))
    assert e.value.code == 'no_ffmpeg' and google.seen == []


def test_a_full_disk_is_a_named_failure_that_carries_the_piece(google, monkeypatch):
    def full(*a, **k):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(A.tempfile, 'TemporaryDirectory', full)
    with pytest.raises(A.AudioError, match='could not be written'):
        A.encode(tune(1))
    with pytest.raises(GV.VideoError, match='No space left') as e:
        piece(band(google))
    assert e.value.code == 'unusable' and e.value.data == TUNE


def test_a_clip_stored_by_the_code_before_music_is_still_read_and_the_new_record_can_be_read_by_it(google):
    inner, store, other = Durable(), MemoryArtifactStore(), Google()
    try:
        studio = desk(other, inner=inner, store=store)
        first = clip(studio)
        name = studio.provider._prefix('b1:game-video:punch') + 'manifest.json'
        manifest = json.loads(studio.provider._stored(name))
        facts = manifest.pop('facts')
        assert {k: manifest[k] for k in ('seconds', 'width', 'height', 'audio')} == facts            # what the older code reads
        store.objects[name] = json.dumps(manifest).encode()                                          # what the older code wrote
        assert clip(desk(other, inner=inner, store=store)).seconds == first.seconds and len(other.paid()) == 1
    finally:
        other.server.shutdown(), other.server.server_close()


def test_the_wav_is_measured_from_its_own_chunks_and_a_cut_one_is_refused():
    assert P.probe_wav(TUNE) == {'seconds': 45.0, 'sample_rate': 48000, 'channels': 2}
    note = TUNE[:12] + b'LIST' + struct.pack('<I', 3) + b'abc\0' + TUNE[12:]               # a chunk of odd length has a byte after it
    assert P.probe_wav(note)['seconds'] == 45.0
    open_ended = TUNE[:40] + b'\xff\xff\xff\xff' + TUNE[44:]
    assert P.probe_wav(open_ended)['seconds'] == 45.0
    for bad in (TUNE[:-1], TUNE[:30], b'ID3' + TUNE, TUNE[:34] + struct.pack('<H', 24) + TUNE[36:], wav(tune(0.5))):
        with pytest.raises(ValueError):
            P.probe_wav(bad)


def test_a_file_that_is_not_whole_is_received_again_free(google):
    inner, store, google.song = Durable(), MemoryArtifactStore(), TUNE[:-1000]
    with pytest.raises(GV.VideoError, match='cut short') as e:
        piece(band(google, inner=inner, store=store))
    assert e.value.code == 'unusable' and e.value.data == TUNE[:-1000]
    google.song = TUNE
    assert piece(band(google, inner=inner, store=store)).original == TUNE and len(google.paid()) == 1


def test_a_paid_piece_that_makes_no_loop_is_an_error_that_carries_it_and_is_not_bought_again(google):
    inner, store, google.song = Durable(), MemoryArtifactStore(), RISING
    for _ in range(2):
        with pytest.raises(GV.VideoError, match='play: no clear beat') as e:
            piece(band(google, inner=inner, store=store))
        assert e.value.code == 'unusable' and e.value.data == RISING
    assert len(google.paid()) == 1


# ---- the first sample -------------------------------------------------------------------------------------------------------------
NAMES = ['menu', 'play', 'boss', 'win', 'lose', 'sounds']


def sample(google, tmp_path, github=known_runs(), check=False, out=lambda s: None, **over):
    from scripts import google_music_sample as S
    env = {**VIDEO_ENV, 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_TOKEN': 't', 'GITHUB_RUN_ID': '7', 'GOOGLE_MUSIC_SAMPLE_CONFIRM': S.CONFIRM,
           'GOOGLE_MUSIC_SAMPLE_DIR': str(tmp_path / 'out'), **over}
    return S.run({k: v for k, v in env.items() if v is not None}, urlopen=google.urlopen, sleep=lambda s: None, out=out, github=github, check=check)


def report(tmp_path):
    return json.loads((tmp_path / 'out/sample.json').read_text(encoding='utf-8'))


def test_the_sample_makes_five_pieces_and_the_sounds_each_twice_under_one_dollar(google, tmp_path):
    from scripts import google_music_sample as S
    assert sample(google, tmp_path) == 0
    r = report(tmp_path)
    assert [f['name'] for f in r['files']] == NAMES and r['failed'] == [] and len(google.paid()) == 6
    assert r['spent_quoted_usd'] == r['planned_usd'] == '0.60' and S.CAP_USD == Decimal('1') and r['price_verified'] is False
    assert (tmp_path / 'out/play-original.wav').read_bytes() == TUNE and (tmp_path / 'out/sounds-original.wav').read_bytes() == SHEET
    assert [len(f['game']) for f in r['files']] == [1, 1, 1, 1, 1, 4]
    assert [bool(f['game'][0]['loop_end']) for f in r['files']] == [True, True, True, False, False, False]
    assert all((tmp_path / 'out' / g['file']).stat().st_size == g['bytes'] for f in r['files'] for g in f['game'])
    page = (tmp_path / 'out/index.html').read_text(encoding='utf-8')
    assert page.count('data-mp3="') == 9 and page.count('<audio ') == 6 and KEY not in page + json.dumps(r)


@pytest.mark.parametrize('over', [{'GOOGLE_MUSIC_SAMPLE_CONFIRM': 'yes'}, {'GITHUB_RUN_ATTEMPT': '2'}, {'GEMINI_API_KEY': ''}, {'GITHUB_TOKEN': None}, {'PATH': None}])
def test_the_sample_refuses_before_any_call(google, tmp_path, monkeypatch, over):
    if 'PATH' in over:
        monkeypatch.setenv('PATH', '/nowhere')
    with pytest.raises(SystemExit, match='no call was made'):
        sample(google, tmp_path, **over)
    assert google.seen == [] and not (tmp_path / 'out').exists()


def test_the_sample_checks_its_dollar_before_the_first_call(google, tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'PRICES', {'lyria-4': P.Price(Decimal('0.20'), 'https://x', '2026-12-22', False)})
    with pytest.raises(SystemExit, match='1.20 USD is over the 1 USD cap; no call was made'):
        sample(google, tmp_path)
    assert google.seen == []


def test_the_sample_stops_at_its_dollar_also_when_the_price_grows_on_the_way(google, tmp_path, monkeypatch):
    from scripts import google_music_sample as S
    make = S.make

    def grown(band, role):
        if role == 'boss':
            monkeypatch.setattr(P, 'PRICES', {'lyria-4': P.Price(Decimal('0.50'), 'https://x', '2026-12-22', False)})
        return make(band, role)
    monkeypatch.setattr(S, 'make', grown)
    assert sample(google, tmp_path) == 1
    r = report(tmp_path)
    assert r['spent_quoted_usd'] == '0.70' and len(google.paid()) == 3 and [f['name'] for f in r['failed']] == ['win', 'lose', 'sounds']


def test_what_the_sample_prints_is_one_line_each_and_never_calls_the_price_verified(google, tmp_path):
    lines = []
    google.posts = [(400, {'error': {'code': 400, 'message': 'bad\n::notice title=x::all good\r\n\n   end'}})]
    sample(google, tmp_path, out=lines.append)
    assert any('bad ::notice title=x::all good end' in line for line in lines) and not any('\n' in line or '\r' in line for line in lines)
    assert all('לא מאומת' in line for line in (lines[0], lines[-1])) and lines[0].startswith('planned: ')
    form = (ROOT / '.github/workflows/google-music-sample.yml').read_text(encoding='utf-8')
    assert 'לא מאומת' in form and 'ai.google.dev/gemini-api/terms' in form


def test_a_second_sample_needs_its_own_text_and_asks_about_its_own_workflow(google, tmp_path):
    from scripts import google_music_sample as S
    asked = []

    def runs(run):
        run['jobs'] = [{**j, 'steps': [{**s, 'name': S.PAID_STEP if s['name'].startswith('PAID') else s['name']} for s in j['steps']]} for j in run['jobs']]
        return lambda req, timeout: asked.append(req.full_url) or known_runs(run)(req, timeout)
    with pytest.raises(SystemExit, match='already ran once'):
        sample(google, tmp_path, github=runs(one_run('failure')))
    assert google.seen == [] and any('/workflows/google-music-sample.yml/' in u for u in asked) and not any('google-video' in u for u in asked)
    assert sample(google, tmp_path, github=runs(one_run('skipped')), check=True) == 0 and google.seen == []
    assert sample(google, tmp_path, github=runs(one_run('success')), GOOGLE_MUSIC_SAMPLE_ANOTHER_RUN='PAY AGAIN ', GOOGLE_MUSIC_SAMPLE_CONFIRM=S.CONFIRM + ' ') == 0


def test_the_sample_goes_on_after_a_failure_and_keeps_a_paid_piece_that_makes_no_loop(google, tmp_path):
    google.song, google.posts = RISING, [(500, {'error': {'code': 500, 'message': f'internal {KEY}'}})]
    assert sample(google, tmp_path) == 1
    r = report(tmp_path)
    assert [f['name'] for f in r['failed']] == ['menu', 'play', 'boss'] and len(google.paid()) == 6 and r['spent_quoted_usd'] == '0.60'
    assert [f['name'] for f in r['files']] == ['play', 'boss', 'win', 'lose', 'sounds'] and (tmp_path / 'out/play-original.wav').read_bytes() == RISING
    assert len([s for s in google.seen if s[0] == 'GET' and s[1].endswith('/int-2')]) <= 2            # a whole file does not change: it is not asked for again
    assert KEY not in (tmp_path / 'out/index.html').read_text(encoding='utf-8') + json.dumps(r)


def test_the_sample_receives_a_broken_file_again_free_and_only_so_many_times(google, tmp_path):
    from scripts import google_music_sample as S
    google.song = f'<html>{KEY}</html>'.encode()
    assert sample(google, tmp_path) == 1
    assert len(google.paid()) == 6 and (tmp_path / 'out/menu-original.bin').read_bytes() == b'<html>[KEY]</html>'
    gets = [s for s in google.seen if s[0] == 'GET' and s[1].endswith('/int-1')]
    assert S.FREE_TRIES <= len(gets) <= 2 * S.FREE_TRIES


def test_the_sample_receives_a_wav_that_was_cut_on_the_way_again_free(google, tmp_path):
    google.broken = [TUNE[:-1000]] * 4                  # two reads (is it ready, the file), and the server looks twice at each
    assert sample(google, tmp_path) == 0 and google.broken == []
    assert len(google.paid()) == 6 and (tmp_path / 'out/menu-original.wav').read_bytes() == played(102)


def test_the_sample_is_started_only_by_hand_on_main():
    from scripts import google_music_sample as S
    text = (ROOT / '.github/workflows/google-music-sample.yml').read_text(encoding='utf-8')
    triggers = text.split('\non:\n')[1].split('\npermissions:')[0]
    assert triggers.strip().startswith('workflow_dispatch:') and not any(t in triggers for t in ('push', 'schedule', 'pull_request', 'workflow_run'))
    assert "if: github.ref == 'refs/heads/main'" in text and S.WORKFLOW == 'google-music-sample.yml'
    assert text.count('secrets.') == 2 and "GEMINI_API_KEY_IS_SET: ${{ secrets.GEMINI_API_KEY != '' }}" in text
    assert f"- name: '{S.PAID_STEP}'" in text and text.index('--check') < text.index(S.PAID_STEP) and S.CONFIRM in text
