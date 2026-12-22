"""Music for a game: ONE function, `make_piece`, for whoever builds the game (the owner 2026-12-22, warehouse 137/153: music and sounds made
by Google's model, for games of his own account only; a song for a website and a song as a product stay in the warehouse).

    from omni_prod.game_music import Brief, make_piece, open_band
    piece = make_piece(band, role='play', brief=Brief('orchestral', 'heroic', 'D minor', 120))
    piece.sound.data, piece.sound.loop_start, piece.original        # or VideoError with .code and .reason

Promised, as for a clip (game_video.py, whose money, waiting and errors are used here): a role of a build is paid for once, whatever is asked
later; nothing is sent without a price, with the spend switches off or past the build's one cap (MAX_BUILD_USD: pictures, video and music
together); a failure is an error with a reason, and the game keeps the sounds it has today.

What Google reads is written here from closed lists. A build chooses among them and can add no word of its own, so no artist, song or game can be named.
No build step calls this yet."""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal

from . import game_audio as A
from .game_video import MODES, Studio, VideoError, bought, music_prefix

log = logging.getLogger(__name__)
NO_LICENCE = "music needs OMNI_GOOGLE_MUSIC_COMMERCIAL_USE=true: the owner has not confirmed Google's terms for commercial use"
GENRES = {
    'arcade': 'bright retro arcade electronics: square-wave melody, round synth bass, crisp electronic drums',
    'orchestral': 'full cinematic orchestra: driving low strings, bold brass, deep taiko drums, high woodwind runs',
    'electronic': 'modern energetic electronic music: pulsing bass, wide synth chords, tight punchy drums, a plucked lead',
    'rock': 'hard-driving instrumental rock: distorted rhythm guitar, a melodic lead guitar, electric bass, live drums',
    'funk': 'tight funk groove: slap bass, clavinet, muted guitar, short horn stabs, dry live drums',
    'jazz': 'swinging small jazz band: walking upright bass, brushed drums, piano chords, muted trumpet melody',
    'latin': 'lively latin dance band: congas, timbales, piano montuno, upright bass, bright trumpets',
    'levant': 'eastern Mediterranean ensemble: oud and qanun melody, darbuka and riq rhythm, warm strings, modern bass',
    'east-asian': 'east Asian ensemble with a modern beat: koto and shamisen melody, bamboo flute, taiko drums, deep bass',
    'folk': 'warm acoustic folk band: fingerpicked guitar, fiddle melody, hand percussion, upright bass',
    'ambient': 'calm atmospheric music: soft felt piano, slow synth pads, distant bells, very light percussion',
    'tropical': 'sunny island band: steel drum melody, ukulele, relaxed bass, shakers and light drums',
    'hip-hop': 'instrumental hip-hop: heavy drums, deep sub bass, a short piano motif, dusty texture',
}
MOODS = ('heroic', 'playful', 'tense', 'mysterious', 'joyful', 'dark', 'calm', 'triumphant', 'aggressive', 'dreamy', 'epic', 'mischievous')
KEYS = tuple(f'{note} {mode}' for note in ('C', 'D', 'E', 'F', 'G', 'A', 'B', 'E flat', 'B flat', 'F sharp') for mode in ('major', 'minor'))
LOW_BPM, HIGH_BPM = 70, 180
LOOP = ('The same energy from the first bar to the last: no intro, no build-up, no breakdown, no ending and no fade. Steady 4/4 at exactly {bpm} BPM. '
        'The same 8-bar melody and chords come round again and again, so any part can repeat without a break. Leave room in the middle for sound effects.')
ROLES = {       # role: (what it is, tempo against the brief's, is it a loop)
    'menu': ('Title screen music for a video game: a memorable, inviting version of the main melody, lighter drums.', 0.85, True),
    'play': ('Main action music for a video game: the full band, a strong melody that stays interesting for many minutes.', 1.0, True),
    'boss': ('Boss battle music for a video game: heavier, faster, more dangerous, insistent low rhythm.', 1.15, True),
    'win': ('A victory fanfare for a video game. [0:00 - 0:05] The whole fanfare at once from the first moment, rising to one bright final chord. '
            '[0:05 - 0:08] The final chord rings out alone. [0:08 - 0:45] Silence.', 1.0, False),
    'lose': ('A short defeat motif for a video game. [0:00 - 0:05] From the first moment, a falling phrase that ends on one low, soft final chord. '
             '[0:05 - 0:08] The final chord fades alone. [0:08 - 0:45] Silence.', 0.8, False),
}


@dataclass(frozen=True)
class Brief:
    """The sound of one game; the same for all its pieces, so that they belong together."""
    genre: str
    mood: str
    key: str
    bpm: int

    def __post_init__(self):
        for name, value, known in (('genre', self.genre, tuple(GENRES)), ('mood', self.mood, MOODS), ('key', self.key, KEYS)):
            if value not in known:
                raise ValueError(f'the {name} of the music must be one of {list(known)}, not {value!r}')
        if type(self.bpm) is not int or not LOW_BPM <= self.bpm <= HIGH_BPM:
            raise ValueError(f'the tempo is a whole number from {LOW_BPM} to {HIGH_BPM} BPM, not {self.bpm!r}')


@dataclass(frozen=True)
class Piece:
    role: str
    sound: A.Sound              # what the game carries
    original: bytes             # audio/wav, as Google made it
    original_seconds: float
    quoted_usd: Decimal
    price_verified: bool
    request_id: str
    reused: bool                # True: paid for by an earlier request of this build


def music_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_MUSIC') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_MUSIC must be one of {list(MODES)}, not {raw!r}')
    return raw


def music_enabled(account_id, env=None) -> bool:
    """Only the owner's own account, hard-coded, and only with OMNI_GAME_MUSIC=owner. The inventory keeps this model blocked until the owner has
    read Google's terms for commercial use, so the flag without that word is an error and not a quiet yes."""
    env = os.environ if env is None else env
    if music_mode(env) == 'off':
        return False
    from .pricing import owner_account
    from .providers.google_music import commercial_use
    if not owner_account(account_id):
        return False
    if not commercial_use(env):
        raise RuntimeError(NO_LICENCE)
    return True


def open_band(build_id: str, *, env, journal, artifact_store, urlopen=None, sample_before_the_licence_word: bool = False, **wait) -> Studio:
    """The provider the deployment chose for music (OMNI_MEDIA_PROVIDER_SONG), or a loud error. `journal` is game_video.budget_journal's.
    Nothing is paid for without the owner's word about the licence. The one exception, by its name, is scripts/google_music_sample.py: the owner
    starts it himself, after reading the terms its form points at, to hear what he is deciding about; its pieces go into no game."""
    from .providers.google_music import commercial_use
    if not commercial_use(env) and not sample_before_the_licence_word:
        raise RuntimeError(NO_LICENCE)
    from .intelligence.media_providers import media_registry, resolve
    from .providers.google_music import GoogleMusicProvider
    registry = media_registry([GoogleMusicProvider(env, journal=journal, artifact_store=artifact_store, urlopen=urlopen, sleep=wait.get('sleep'))])
    return Studio(resolve('song', registry, env), build_id, **wait)


def tempo(role: str, brief: Brief) -> int:
    return max(60, min(190, round(brief.bpm * ROLES[role][1])))


def description(role: str, brief: Brief) -> str:
    what, _speed, loops = ROLES[role]
    bpm = tempo(role, brief)
    return ' '.join([what, f'Sound: {GENRES[brief.genre]}.', f'Mood: {brief.mood}. Key: {brief.key}.',
                     LOOP.format(bpm=bpm) if loops else f'{bpm} BPM.', 'An original composition. About 45 seconds.'])


def _requirement(role: str, prompt: str):
    from .capabilities import CapabilityRequirement
    from .providers.google_music import CAPABILITY
    return CapabilityRequirement(id=f'game-music-{role}', key=CAPABILITY, purpose='music of the game', required=False, constraints={'prompt': prompt})


def buy(band: Studio, *, role: str, prompt: str):
    """The file as Google made it: (wav, seconds, quoted, request id, reused). Every failure is a VideoError."""
    if band is None:
        raise VideoError('input', 'music is not on for this build (OMNI_GAME_MUSIC)')
    if not A.ready():           # before the money, not after it
        raise VideoError('no_ffmpeg', 'ffmpeg is not installed here: a piece could not be cut, so none was asked for')
    result, handle, quoted, reused = bought(band, _requirement(role, prompt), music_prefix(band.build_id) + role)
    return result.payloads[0].data, result.artifacts[0].metadata['seconds'], quoted, handle.provider_task_id, reused


def _paid_tempo(band: Studio, role: str, brief: Brief) -> int:
    """The tempo of the piece that was paid for: a later brief may ask for another one and still gets the first piece."""
    asked = band.provider.asked(music_prefix(band.build_id) + role, _requirement(role, description(role, brief)))
    found = re.search(r'exactly (\d+) BPM', asked or '')
    if found is None:
        log.warning('GAME_MUSIC_TEMPO_UNKNOWN build=%s role=%s: cut at the tempo of the present brief', band.build_id, role)
        return tempo(role, brief)
    return int(found[1])


def cut(role: str, data: bytes, how):
    """`how` over the sound of a paid file. Whatever goes wrong leaves as VideoError 'unusable' with the file in it: it is paid for."""
    try:
        return how(A.decode(data))
    except A.AudioError as exc:
        raise VideoError('unusable', f'{role}: {exc}', data=data) from None
    except Exception as exc:        # noqa: BLE001 -- a fault of the cutter must not hide the piece that was paid for
        raise VideoError('unusable', f'{role}: the sound could not be cut ({type(exc).__name__}: {exc})', data=data) from exc


def make_piece(band: Studio, *, role: str, brief: Brief) -> Piece:
    """One piece, ready for the page. When Google's file cannot be cut into one, VideoError 'unusable' carries it in `.data`: it is paid for and kept,
    and asking again returns the same file."""
    from .providers.google_music import MODEL, PRICES
    if role not in ROLES:
        raise VideoError('input', f'a piece is one of {list(ROLES)}, not {role!r}')
    data, seconds, quoted, request_id, reused = buy(band, role=role, prompt=description(role, brief))
    sound = cut(role, data, lambda x: A.make_loop(x, bpm=_paid_tempo(band, role, brief)) if ROLES[role][2] else A.make_sting(x))
    return Piece(role, sound, data, seconds, quoted, PRICES[MODEL].verified, request_id, reused)
