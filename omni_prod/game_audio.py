"""A piece of music as Google made it -> what a game's page carries: a loop that has no seam, a short ending, or single sounds cut apart.
No network and no money here. ffmpeg decodes and encodes; the cutting is done on the samples.

A loop: the file holds the end of the loop, the loop, and its beginning again (PAD seconds on each side). A player that repeats
[loop_start, loop_end] hears one period from wherever the decoder put the first sample, so the silence an MP3 decoder may add at the
start (browsers differ) cannot open a gap."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RATE = 48_000
KBPS = 64                       # measured 2026-12-22: 45 s = 360,429 bytes; whether it sounds good enough is for the owner's ear
LOOP_SECONDS, STING_SECONDS = 30.0, 6.0
PAD = 0.25
FADE = 0.03                     # of the seam itself
RMS, PEAK = 10 ** (-18 / 20), 10 ** (-1.5 / 20)
HOP, FRAME = 480, 1024          # 10 ms
# The seam's distance against that of two unrelated moments of the same piece (1.0 = no better). An ESTIMATE from few sounds: 0.35 to 0.6 on Google's two
# published samples of 20 s at tempos we guessed, once 0.67 (2026-12-22); 0.68 on a tone that only rises and never comes back.
SEAM_LIMIT = 0.65
MAX_SOUNDS = 12
TEMPO_ERROR = 0.15              # how far from the asked tempo the beat is looked for; wider would take in 4/5 and 6/5 of it
# The beat is there when seven of ten of its multiples find the piece like itself: at most this share of what any two moments give (1.0 = no beat), and
# better by BEAT_LEAD than every other tempo. An ESTIMATE (2026-12-22): right tempos gave up to 0.86, wrong ones 0.90 and more, on made sounds and on one of
# Google's two published samples; the other has no beat this can find.
BEAT_LIMIT, BEAT_LEAD = 0.88, 0.04
MAX_SECONDS = 90                # of a piece that is looked at: 45 are asked for, and five minutes would take a gigabyte
SILENT = 0.003                  # of the piece's own peak (-50 dB)


class AudioError(RuntimeError):
    """The sound could not become what was asked. Nothing stands in for it."""


@dataclass(frozen=True)
class Sound:
    data: bytes                 # audio/mpeg
    seconds: float              # of what is heard: one period of a loop, or the whole sound
    loop_start: float | None    # None: it plays once
    loop_end: float | None
    seam: float | None          # see SEAM_LIMIT


def ready() -> bool:
    return shutil.which('ffmpeg') is not None


def _ffmpeg(args, data=None) -> bytes:
    if not ready():
        raise AudioError('ffmpeg is not installed')
    try:
        done = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', *args] if data is None else ['ffmpeg', '-v', 'error', '-y', *args],
                              input=data, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise AudioError('ffmpeg did not finish in 120 seconds') from None
    except OSError as exc:
        raise AudioError(f'ffmpeg could not run: {exc}') from None
    if done.returncode:
        raise AudioError(f'ffmpeg: {done.stderr.decode("utf-8", "replace")[:300]}')
    return done.stdout


def decode(data: bytes) -> np.ndarray:
    """(samples, 2) floats at RATE, of the first MAX_SECONDS."""
    raw = _ffmpeg(['-i', 'pipe:0', '-t', str(MAX_SECONDS), '-f', 's16le', '-ac', '2', '-ar', str(RATE), 'pipe:1'], data)
    x = np.frombuffer(raw[:len(raw) // 4 * 4], '<i2').reshape(-1, 2).astype(np.float32) / 32768
    if len(x) < RATE // 10 or np.abs(x).max() < 0.001:
        raise AudioError('there is no sound in the file')
    return x


def encode(x: np.ndarray) -> bytes:
    try:
        return _encode(x)
    except OSError as exc:
        raise AudioError(f'the sound could not be written: {exc}') from None


def _encode(x: np.ndarray) -> bytes:
    with tempfile.TemporaryDirectory() as folder:           # a file, not a pipe: the header of an MP3 is written at the end
        out = Path(folder) / 'a.mp3'
        _ffmpeg(['-f', 's16le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0', '-map_metadata', '-1', '-c:a', 'libmp3lame', '-b:a', f'{KBPS}k', str(out)],
                (np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
        return out.read_bytes()


def _level(x: np.ndarray) -> np.ndarray:
    """One gain for the whole sound (a gain that moves would open the loop), so the pieces of a game are about as loud as each other."""
    return x * min(RMS / max(float(np.sqrt(np.mean(x ** 2))), 1e-6), PEAK / max(float(np.abs(x).max()), 1e-6))


def _features(mono: np.ndarray) -> np.ndarray:
    n = (len(mono) - FRAME) // HOP
    frames = np.lib.stride_tricks.sliding_window_view(mono, FRAME)[::HOP][:n] * np.hanning(FRAME)
    spectrum = np.abs(np.fft.rfft(frames, axis=1))
    edges = np.unique(np.geomspace(1, FRAME // 2, 33).astype(int))
    return np.log1p(20 * np.add.reduceat(spectrum, edges[:-1], axis=1)).astype(np.float32)


def _apart(f: np.ndarray) -> np.ndarray:
    """How unlike itself the whole piece is, for each shift in hops (the mean squared distance of its features)."""
    n, size = len(f), 2 * len(f)
    f = f - f.mean(axis=0)
    spectrum = np.abs(np.fft.rfft(f.astype(np.float64), size, axis=0)) ** 2
    same = np.fft.irfft(spectrum.sum(axis=1), size)[:n]
    power = np.concatenate(([0.0], np.cumsum(np.sum(f.astype(np.float64) ** 2, axis=1))))
    shifts = np.arange(n)
    return (power[n] - power[shifts] + power[n - shifts] - 2 * same) / ((n - shifts) * f.shape[1])


def _beat(f: np.ndarray, bpm: int) -> float:
    """The length of a beat in hops, as the piece plays it: near the asked tempo (the model keeps it only about right), the one whose multiples find
    the starts of the notes again and again. One second around the seam cannot tell this; the whole piece can. A piece with no clear beat there is an
    AudioError: a loop off the beat stumbles at every repeat."""
    starts = np.maximum(np.diff(f, axis=0, prepend=f[:1]), 0)
    smooth = np.hanning(7) / np.hanning(7).sum()
    apart = _apart(np.apply_along_axis(lambda band: np.convolve(band, smooth, 'same'), 0, starts))
    asked, reach = 60 / bpm * RATE / HOP, int(len(apart) * 0.6)
    lengths = asked * np.arange(1 - TEMPO_ERROR, 1 + TEMPO_ERROR, 0.0002)
    times = np.arange(1, max(2, int(reach / lengths[-1])))
    unlike = np.array([np.quantile(apart[np.rint(times * b).astype(int)], 0.7) for b in lengths]) / max(float(apart[30:reach].mean()), 1e-9)
    at = int(np.argmin(unlike))
    others = unlike[np.abs(lengths / lengths[at] - 1) > 0.02]
    if not 2 < at < len(lengths) - 3 or unlike[at] > BEAT_LIMIT or others.min() - unlike[at] < BEAT_LEAD:
        raise AudioError(f'no clear beat within {TEMPO_ERROR:.0%} of {bpm} BPM (best {6000 / lengths[at]:.1f} BPM at {unlike[at]:.2f}, next {others.min():.2f})')
    return float(lengths[at])


def make_loop(x: np.ndarray, *, bpm: int, longest: float = LOOP_SECONDS) -> Sound:
    """The stretch of whole 4-bar phrases, at most `longest` seconds and with no silence of a second in it, whose end runs into its beginning best."""
    heard = np.flatnonzero(_loud(x, SILENT))
    x = x[heard[0] * HOP:(heard[-1] + 1) * HOP]
    if len(x) < 4 * RATE:
        raise AudioError(f'the piece is too short for a loop ({len(x) / RATE:.1f} seconds of sound)')
    mono = x.mean(axis=1)
    f, near, best = _features(mono), 50, None           # half a second on each side of the seam is compared
    phrase = 16 * _beat(f, bpm)
    counts = [n for n in range(1, 9) if n * phrase * HOP / RATE <= longest]
    counts = [n for n in counts if n * phrase * HOP / RATE >= longest / 2] or counts[-1:]
    if not counts:
        raise AudioError(f'a phrase at {bpm} BPM is longer than {longest} seconds')
    unrelated = float(np.mean((f - np.roll(f, len(f) // 2 + 37, axis=0)) ** 2)) or 1e-9
    heard = np.concatenate(([-1], np.flatnonzero(_loud(x, SILENT)), [len(f) + 200]))
    dead = np.zeros(len(f) + 1)                         # how many hops up to here lie in a silence of a second
    for a, b in zip(heard, heard[1:]):
        if b - a > RATE // HOP:
            dead[a + 1:b] = 1
    dead = np.concatenate(([0.0], np.cumsum(dead)))
    for n in counts:
        for lag in range(round(n * phrase) - 2, round(n * phrase) + 3):
            if len(f) - lag < 2 * near + 2:
                continue
            d = np.concatenate(([0.0], np.cumsum(np.mean((f[lag:] - f[:-lag]) ** 2, axis=1, dtype=np.float64))))
            around = (d[2 * near:] - d[:-2 * near]) / (2 * near)
            at = np.arange(len(around))
            around = np.where(dead[at + lag + 2 * near] > dead[at], np.inf, around)
            at = int(np.argmin(around))
            if np.isfinite(around[at]) and (best is None or around[at] < best[0]):
                best = (float(around[at]), at + near, lag)
    if best is None:
        raise AudioError(f'no stretch of the piece is long enough and free of silence ({len(x) / RATE:.1f} seconds of sound)')
    seam = best[0] / unrelated
    if seam > SEAM_LIMIT:
        raise AudioError(f'no part of the piece runs back into itself (seam {seam:.2f}, at most {SEAM_LIMIT})')
    start, length, fade = best[1] * HOP + FRAME // 2, best[2] * HOP, int(FADE * RATE)
    # to the sample: slide the end by at most one hop to where the two waves agree
    here = mono[start - fade:start + fade]
    slides = [s for s in range(-HOP, HOP + 1) if start + length + s + fade <= len(mono)]
    length += min(slides, key=lambda s: float(np.sum((here - mono[start + length + s - fade:start + length + s + fade]) ** 2)), default=0)
    loop = x[start:start + length].copy()
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    loop[-fade:] = loop[-fade:] * (1 - ramp) + x[start - fade:start] * ramp        # the last sample is the one before the first
    loop, pad = _level(loop), int(PAD * RATE)
    return Sound(encode(np.concatenate((loop[-pad:], loop, loop[:pad]))), round(length / RATE, 4), PAD, PAD + length / RATE, round(seam, 3))


def _loud(x: np.ndarray, floor: float) -> np.ndarray:
    """For each 10 ms: is there sound above `floor` of the piece's own peak."""
    n = len(x) // HOP
    level = np.abs(x[:n * HOP]).max(axis=1).reshape(n, HOP).max(axis=1)
    return level > floor * float(np.abs(x).max())


def make_sting(x: np.ndarray, *, longest: float = STING_SECONDS) -> Sound:
    """The opening of the piece, without the silence before it, faded out at the end."""
    first = int(np.argmax(_loud(x, 0.01))) * HOP
    cut = x[first:first + int(longest * RATE)].copy()
    last = len(cut) - int(np.argmax(_loud(cut, 0.01)[::-1])) * HOP
    cut = cut[:max(last, RATE // 2)]
    fade = min(int(1.2 * RATE), len(cut) // 2)
    cut[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None] ** 2
    return Sound(encode(_level(cut)), round(len(cut) / RATE, 3), None, None, None)


def split_sounds(x: np.ndarray, *, quiet: float = 0.25) -> list[Sound]:
    """Single sounds that stand apart by at least `quiet` seconds of near silence. One long sound means the piece did not come apart: AudioError."""
    loud, gap, spans = _loud(x, 0.02), int(quiet * RATE / HOP), []
    for i in np.flatnonzero(loud):
        if spans and i - spans[-1][1] <= gap:
            spans[-1][1] = int(i)
        else:
            spans.append([int(i), int(i)])
    spans = [(a, b + 1) for a, b in spans if b + 1 - a >= 3]
    if not 2 <= len(spans) <= MAX_SOUNDS:
        raise AudioError(f'the piece did not come apart into single sounds ({len(spans)} found)')
    out = []
    for a, b in spans:
        cut = x[max(0, a * HOP - 96):b * HOP].copy()
        fade = min(HOP, len(cut) // 4)
        cut[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
        out.append(Sound(encode(_level(cut)), round(len(cut) / RATE, 3), None, None, None))
    return out
