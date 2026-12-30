"""From a Google video to what the game plays (owner's order 2026-12-22: every character moves by Google's own animation, nothing is animated in code).

This module starts AFTER there is an MP4: the provider (omni_prod/video_provider.py, another branch) turns a first picture, an optional last picture, reference pictures and a
description into an MP4 and says what it cost; here an MP4 becomes
- a MOTION: N transparent frames in one strip (a WebP with alpha), the feet of every frame on one line and the body on one middle, one size, rejected whole with the reason when a frame is empty, cut
  at the edge of the picture, has no flat green ground, or when the frames do not move. A rejected motion is NEVER replaced by a drawing or by an animation made in code: the report says
  the role, the motion and the reason, and the character keeps its standing picture;
- a LIVE BACKGROUND: the MP4 as it is (audio taken off), a poster of its first frame, and a measure of how well its last frame meets its first (a loop with a jump is rejected).
OMNI_GAME_VIDEO=off (default) | owner (game_video.MODES). An unknown value raises. Off: nothing here runs and the build is the one main makes.
ffmpeg decodes (it is on the worker image only when the image says so: a missing ffmpeg is a loud VideoError, not a silent skip).
Tests: tests/test_game_motion.py (the MP4s are made by ffmpeg from PIL frames: no provider, no money)."""
from __future__ import annotations

import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from decimal import Decimal

from . import game_motion_catalog as CAT
from . import game_moves as MV
from . import game_motion_plan as MP
from . import game_roster as R
from .game_video import Clip, VideoError as ProviderError, make_clip      # the provider's function (PR #903): tests replace `make_clip` here
from .storage import ArtifactIntegrityError


class VideoError(RuntimeError):
    """The video could not be turned into what the game plays (the reason is in the message). The caller says so and shows the still picture; it never draws a substitute."""


@dataclass(frozen=True)
class Motion:
    strip: bytes            # one PNG, `frames` frames side by side, each fw x fh, transparent
    frames: int
    fw: int
    fh: int
    fps: int
    loop: bool
    src_h: int              # the height in the video's own pixels of the box every frame was cut to: the game draws one motion against another by this (the same scale in every clip)
    report: dict
    ax: float = 0.5         # where the BODY stands in a frame, as a share of the frame's width (the first frame's legs): the game draws the frame with this point at the character's x, so the body does not jump sideways when the reach of a strike widens the frame
    pp: bool = False        # the strip is played forward and then back (a breath taken end to end): no seam
    ref_h: int = 0          # the height of the standing figure in the clip's own pixels (the clip's first frame: the picture the clip was asked from): the game scales every motion by src_h / ref_h, so a motion no longer depends on another one being there
    hit: int | None = None  # a strike: the index (in this strip) of the first frame where the arm or leg is at 97.5% of its farthest reach (the frame the opponent reacts to); None for the others
    clip: bytes | None = None        # only with clip=True: the same motion as a short MP4 on the green (cut_clip), played in place of the strip on a phone that can
    clip_box: tuple | None = None    # where the clip's picture lies over a strip frame, as shares of the frame: (left, top, width, height)
    clip_s: float = 0.0              # the clip's length: the strip's own time, so a game that times itself by the strip is right for the clip
    clip_missing: str | None = None  # clip=True and no clip could be made: the reason (the strip plays)


@dataclass(frozen=True)
class LiveBackground:
    mp4: bytes
    poster: bytes           # PNG of the first frame: shown while the video loads, and in place of it when it cannot play
    seconds: float
    loop_diff: float        # mean absolute difference (0..1) between the last frame and the first
    report: dict


# ---- limits (estimates, not measured on a real Google video: tuned after the first one) ----------------------------------------------------------------
MOTION_MIN_FRAMES, MOTION_MAX_FRAMES = 8, 10     # frames kept of a motion's active part, evenly spread: about 8 a second of the clip, at least 8, at most 16
MOTION_FRAMES_PER_SECOND = 8
MOTION_CYCLE_FRAMES = 12               # frames taken from ONE cycle of a walk or an idle, spread over the whole cycle
CYCLE_SECONDS = (0.6, 2.4)           # the cycle looked for, in seconds of the clip (Google draws a slow walk: one step cycle can take two seconds)
CYCLE_MAX_DIFF = 0.03                # two frames one period apart differ by at most this (mean over the picture, 0-1)
CYCLE_MEDIAN_SHARE = 0.7             # and it is a real dip: the difference at the period is at most this share of the median difference over every lag looked at (a half cycle of a walk looks nearly like the whole one: right foot against left)
RUN_PLAY_FPS = 18                     # a run's cycle is played faster than a walk's
DOWN_SHARE = 0.6                     # a get-up was down when the figure's height fell to this share of the standing one (ESTIMATE)
CYCLE_PLAY_FPS = 12                  # a cycle is played at the pace of the game (about a second), not at the slow pace Google drew it at
STRIKE_MOTIONS = frozenset({'strike-a', 'strike-b', 'attack', 'special'})      # and a role's own move
HIT_SHARE = 0.975                    # the frame of the hit: the first where the reach is this share of the farthest
MOTION_FRAMES = MOTION_MIN_FRAMES    # kept for callers that ask for a fixed number
MOTION_FPS = 10                      # the default of make_motion(fps=): draw_videos plays a motion at the clip's real speed (frames / seconds of its active part)
MOTION_MIME = 'image/webp'           # a strip is a lossy WebP with a clean alpha (PNG was 4 times as large: the repository's 8,000,000 characters, repository_patch.apply_patch, hold it all)
STRIP_WEBP_QUALITIES = (80, 70, 60, 50)
PROGRESS_EVERY_S = 30                # a long step tells the build it is alive at least this often (the window is 900 s: BuildControl.progress)
STRIP_SEARCH_METHOD = 4             # libwebp effort of the search for a size and a quality (0 fastest, 6 slowest): on the real clips method 4 takes 0.1 s a strip and method 6 4 to 9 s
STRIP_SLOW_MARGIN = 1.06             # a searched strip at most this far over STRIP_MAX_BYTES is encoded at method 6 before it is refused: on 48 strips of 4 real clips method 6 was 1.2 to 3.1% smaller than method 4 (review of #905, N1)
STRIP_SIDES = (256, 224, 192)        # the tallest side of a frame, tried in order until the strip fits STRIP_MAX_BYTES at one of the qualities above
RESERVE_CHARS = 900_000              # the page, the server, the manifest, the tests and the report of a game: ESTIMATE (not measured on a real build), kept out of the video's room
CHARACTER_RATIO = '16:9'             # the clips of characters: wide, with a wide empty margin at each side (the punch of a 9:16 clip was cut at the edge; #904 moved to 16:9 for that reason)
SECOND_BODY_SHARE = 0.2              # a detached component at least this share of the figure's is a second body
ACTIVE_EPSILON = 0.004               # a frame differs from the first (or the last) by more than this share of the picture: the motion has begun (or has not ended)
FRAME_MAX_SIDE = 256                 # the tallest side of a frame in the strip (a phone draws a character at most this tall)
EDGE = 2                             # pixels: a figure within this of the frame's edge is a figure cut off
MIN_FIGURE = 0.02                    # a frame is empty when less than this share of it is the figure
FOOT_TOLERANCE = 0.06                # of the frame's height: how far the feet of the frames may be from one line before the alignment
MIN_MOVE = 0.01                      # the two frames that differ most must differ in this share of the box
STRIP_MAX_BYTES = 80_000             # one strip as carried (bytes of the WebP): its text in the repository is a third larger
LOOP_FIGURE_MAX_DIFF = 0.08            # last frame vs first, measured INSIDE the box of the figure (ESTIMATE): legs closed against open differ 0.63% of the whole picture, and a lot in the box
LOOP_MAX_DIFF = 0.03                 # last frame vs first: mean absolute difference (0..1) above this is a loop with a visible jump
BG_MAX_BYTES = 300_000               # one loop as carried (the platform's own limit is 2,000,000, section_library.hero_video.MAX_BYTES; five loops of that would be 13 M characters of the repository's 8 M)
BG_FPS = 24
BG_CRFS = (30, 34, 38, 42)           # tried in order until the file fits BG_MAX_BYTES (measured on a real 10 s loop of 1280x720: 465 KB at 34, 293 KB at 38, 187 KB at 42)
BG_MAX_SECONDS = 10.0
CLIP_MIN_SECONDS = 0.5
DECODE_TIMEOUT_S = 60
BASIS = 'estimate, not measured: tuned after the first real Google video'
CLIP_PATH = 'assets/148ai-clip-{role}-{motion}.mp4'
CLIP_MAX_BYTES = 90_000              # one motion clip as carried (ESTIMATE, not measured on a real Google clip)
CLIP_SIDE = 384                      # the longest side of a clip's picture
CLIP_PAD = 0.06                      # green kept round the strip's box, as a share of it: a frame between two of the strip's may reach a little farther
CLIP_CRFS = (26, 30, 34, 38)


def cut_clip(decoded: list, picked: list, placements: list, union: tuple, size: tuple, sequence: list, seconds: float, label: str) -> tuple[bytes, tuple]:
    """The frames `sequence` (indices into `decoded`) as one MP4 on the frames' own green, cut by the strip's box (`union`, on a canvas of `size`) with a margin of CLIP_PAD. Every frame
    is moved as the strip's frames are: `placements` is, for each index in `picked`, (dx, dy, bottom of the figure), and a frame between two of them takes the linear move. What lies below
    the figure's lowest point is painted green (the line Google keeps under the feet). Nothing is drawn: the pixels are Google's. Returns (mp4, box as shares of a strip frame)."""
    from PIL import Image
    uw, uh = union[2] - union[0], union[3] - union[1]
    crop = (max(0, union[0] - round(uw * CLIP_PAD)), max(0, union[1] - round(uh * CLIP_PAD)), min(size[0], union[2] + round(uw * CLIP_PAD)), min(size[1], union[3] + round(uh * CLIP_PAD)))
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    k = min(1.0, CLIP_SIDE / max(cw, ch))
    out = (max(2, round(cw * k / 2) * 2), max(2, round(ch * k / 2) * 2))
    with tempfile.TemporaryDirectory() as d:
        for n, i in enumerate(sequence):
            hi = next((j for j, p in enumerate(picked) if p >= i), len(picked) - 1)
            lo = hi if picked[hi] <= i or hi == 0 else hi - 1
            t = 0.0 if picked[hi] == picked[lo] else (i - picked[lo]) / (picked[hi] - picked[lo])
            dx, dy = (round(placements[lo][c] + (placements[hi][c] - placements[lo][c]) * t) for c in (0, 1))
            floor = max(placements[lo][2], placements[hi][2])
            frame = Image.open(io.BytesIO(decoded[i])).convert('RGB')
            green = frame.getpixel((1, 1))
            if floor < frame.height:
                frame.paste(green, (0, floor, frame.width, frame.height))
            canvas = Image.new('RGB', size, green)
            canvas.paste(frame, (frame.width // 2 + dx, frame.height // 2 + dy))
            canvas.crop(crop).resize(out, Image.LANCZOS).save(os.path.join(d, f'{n:04d}.png'), compress_level=1)
        src = os.path.join(d, 'in.mp4')
        _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', f'{len(sequence) / seconds:.4f}', '-i', os.path.join(d, '%04d.png'),
              '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv444p', '-threads', '1', src])
        with open(src, 'rb') as f:
            raw = f.read()
    data = platform_mp4(raw, seconds=seconds, label=label, max_bytes=CLIP_MAX_BYTES, crfs=CLIP_CRFS)
    return data, tuple(round(v, 4) for v in ((crop[0] - union[0]) / uw, (crop[1] - union[1]) / uh, cw / uw, ch / uh))


def _ffmpeg() -> str:
    """The ffmpeg to run: the one of the `imageio-ffmpeg` package (requirements-production.txt: a static build with libx264, about 170 MB unpacked, nothing to apt-get), else an `ffmpeg` on the PATH.
    No tool at all is an error with the reason, never a silent skip."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        pass
    path = shutil.which('ffmpeg')
    if not path:
        raise VideoError('ffmpeg is required to read a video: the imageio-ffmpeg package is not installed and there is no ffmpeg on the PATH')
    return path


def _ffmpeg_version(exe: str) -> str:
    try:
        out = subprocess.run([exe, '-version'], capture_output=True, timeout=30, check=False).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoError(f'ffmpeg ({exe}) does not run: {exc}') from exc
    return (out.splitlines() or ['unknown'])[0][:80]


def _run(cmd: list[str]) -> None:
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=DECODE_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as exc:
        raise VideoError(f'ffmpeg did not finish within {DECODE_TIMEOUT_S} s') from exc
    if done.returncode != 0:
        raise VideoError(f'ffmpeg refused the video: {done.stderr.decode("utf-8", "replace").strip()[-300:] or "no message"}')


def probe_seconds(mp4: bytes) -> float:
    """The video's length from its own boxes (providers.google_video.probe_mp4, the reader of #903), not from what the provider said."""
    from .providers.google_video import probe_mp4
    try:
        return float(probe_mp4(mp4)['seconds'])
    except ValueError as exc:
        raise VideoError(f'the video has no readable length: {str(exc)[:200]}') from exc


def decode_frames(mp4: bytes, *, max_frames: int = 240) -> list[bytes]:
    """Every frame of the MP4 as an RGB PNG, in order (at most max_frames: a longer video is refused, not cut)."""
    if not mp4:
        raise VideoError('the video is empty')
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'in.mp4')
        with open(src, 'wb') as f:
            f.write(mp4)
        _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-fps_mode', 'passthrough', '-frames:v', str(max_frames + 1), os.path.join(d, 'f%04d.png')])
        names = sorted(n for n in os.listdir(d) if n.startswith('f') and n.endswith('.png'))
        if not names:
            raise VideoError('the video has no frame')
        if len(names) > max_frames:
            raise VideoError(f'the video has {len(names)} frames: at most {max_frames} are read')
        out = []
        for n in names:
            with open(os.path.join(d, n), 'rb') as f:
                out.append(f.read())
        return out


def _pick(items: list, n: int) -> list:
    if len(items) < n:
        raise VideoError(f'the video has {len(items)} frames, {n} are needed')
    if n == 1:
        return [items[0]]
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]


def _keyed(frame_png: bytes, label: str):
    """A transparent RGBA frame of the figure on the flat green (the same key as every picture: game_studio_art.key_pose), or VideoError with the reason."""
    from . import game_studio_art as GA
    from PIL import Image
    try:
        data = GA.key_pose(frame_png, frame_png)
    except GA.ArtError as exc:
        raise VideoError(f'{label}: {exc}') from exc
    return _strip_ground_line(Image.open(io.BytesIO(data)).convert('RGBA'))


GROUND_LINE_ROWS = 14                # a line drawn under the feet in the first picture is a few pixels thick; more than this is never taken for one
GROUND_LINE_DARK, GROUND_LINE_DARK_SHARE = 90, 0.85     # the line of the real clips is black with a grey edge: its pixels are darker than this (0-255), 85% of the row's
GROUND_LINE_WIDTH = 0.4              # of the picture's width: the opaque pixels of a row this wide are a line, a pair of feet is never that wide


def _strip_ground_line(im):
    """Google keeps a thin line under the feet when the first picture has one (the real clips: 4 rows across the picture, dark with a grey edge). From the lowest opaque row up, the rows whose
    opaque pixels span at least GROUND_LINE_WIDTH of the picture (at most GROUND_LINE_ROWS of them) are made transparent, and one row above them for the edge of the line's drawing; the feet
    above are untouched because a figure is never as wide as the picture."""
    w, h = im.size
    px = im.load()
    rows = []
    for y in range(h - 1, -1, -1):
        row = [px[x, y] for x in range(w) if px[x, y][3] > 8]        # the faint edge of the drawn line counts: the line's lowest row is mostly translucent
        opaque = len(row)
        if opaque == 0:
            if rows:
                break
            continue
        dark = sum(1 for r, g, b, a in row if (r + g + b) / 3 < GROUND_LINE_DARK) / opaque
        if opaque >= GROUND_LINE_WIDTH * w and dark >= GROUND_LINE_DARK_SHARE and len(rows) < GROUND_LINE_ROWS:       # wide AND dark: a boss lying on the ground is wide too, but it is not black
            rows.append(y)
            continue
        break
    if rows:
        rows.append(min(rows) - 1)
    for y in rows:
        for x in range(w):
            px[x, y] = (0, 0, 0, 0)
    return im


def _alpha_box(im):
    alpha = im.getchannel('A').point(lambda a: 255 if a > 40 else 0)
    return alpha, alpha.getbbox()


def _small(frame_png: bytes, side: int = 64):
    """A frame as a small float array (grey, 0-1): the picture the cycle and the clean-frame checks compare."""
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(io.BytesIO(frame_png)).convert('L').resize((side, side)), dtype='float32') / 255.0


def find_cycle(frames: list, seconds: float):
    """(start, length) in frames of ONE clear cycle of a looping motion (a walk step cycle, a breath), or None. A period p (CYCLE_SECONDS of the clip) is clear when it is a dip: the frames p
    apart differ by at most CYCLE_MAX_DIFF and by at most CYCLE_MEDIAN_SHARE of the median difference over every period looked at, and p is not at either end of the range (a clip that only
    drifts, a walk that turns into a run, a one-off movement, differs more the farther apart two frames are and has no dip). The deepest dip wins. None: the caller keeps the old way."""
    import numpy as np
    n = len(frames)
    if n < 8 or seconds <= 0:
        return None
    fps = n / seconds
    lo, hi = max(4, int(np.ceil(CYCLE_SECONDS[0] * fps))), min(int(CYCLE_SECONDS[1] * fps), n - 1 - 4)
    if hi - lo < 6:
        return None
    a = [_small(f) for f in frames]

    def gap(p):
        return float(np.mean([np.abs(a[i] - a[i + p]).mean() for i in range(n - p)]))
    gaps = {p: gap(p) for p in range(lo, hi + 1)}
    best = min(range(lo + 2, hi - 1), key=gaps.get)
    d = gaps[best]
    if d > CYCLE_MAX_DIFF or d > CYCLE_MEDIAN_SHARE * float(np.median(list(gaps.values()))) or not (d < gaps[best - 2] and d < gaps[best + 2]):
        return None
    return 0, best


def _clean(frame_png: bytes):
    """(touches_edge, large_second_body) of a frame on the flat green, measured on a small copy. The green is read from the frame's own four corners (it is about 009010 or 10F010, not a constant)."""
    import numpy as np
    from PIL import Image
    im = np.asarray(Image.open(io.BytesIO(frame_png)).convert('RGB').resize((96, 96)), dtype='int16')
    g = np.median(np.stack([im[:3, :3].reshape(-1, 3), im[:3, -3:].reshape(-1, 3), im[-3:, :3].reshape(-1, 3), im[-3:, -3:].reshape(-1, 3)]).reshape(-1, 3), axis=0)
    mask = np.abs(im - g).sum(axis=2) > 90
    edge = bool(mask[0, :].sum() >= 2 or mask[:, 0].sum() >= 2 or mask[:, -1].sum() >= 2)        # the bottom row is the ground: only the three others
    seen = np.zeros_like(mask)
    sizes = []
    for y, x in zip(*np.nonzero(mask)):
        if seen[y, x]:
            continue
        stack, size = [(y, x)], 0
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            size += 1
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1), (cy + 1, cx + 1), (cy - 1, cx - 1), (cy + 1, cx - 1), (cy - 1, cx + 1)):
                if 0 <= ny < 96 and 0 <= nx < 96 and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        sizes.append(size)
    sizes.sort(reverse=True)
    return edge, len(sizes) > 1 and sizes[1] >= SECOND_BODY_SHARE * sizes[0] and sizes[1] >= 12


def _clean_start(frames: list, label: str) -> tuple[int, int]:
    """(first, end) of the frames of a motion that plays once. Frames at the start where something touches the edge of the picture or a second body is in it (a blow comes in
    from the side) are cut; the motion begins at the first clean frame. A frame like that AFTER it no longer throws the paid clip away when a clean run of at least
    MOTION_MIN_FRAMES frames is left: the longest such run is the motion. With none the motion is refused, with the reason."""
    marks = [_clean(f) for f in frames]
    clean = [not (edge or second) for edge, second in marks]
    first = next((i for i, ok in enumerate(clean) if ok), None)
    if first is None:
        raise VideoError(f'{label}: no frame of the clip is clean (something touches the edge of the picture or a second body is in it in all {len(frames)})')
    if all(clean[first:]):
        return first, len(frames)
    runs = [(i, next((j for j in range(i, len(clean)) if not clean[j]), len(clean))) for i in range(first, len(clean)) if clean[i] and (i == first or not clean[i - 1])]
    a, b = max(runs, key=lambda r: r[1] - r[0])
    if b - a < MOTION_MIN_FRAMES:
        i = next(i for i in range(first, len(frames)) if not clean[i])
        raise VideoError(f'{label}: frame {i + 1} of {len(frames)} has {"a second body" if marks[i][1] else "something at the edge of the picture"} after the clean frame {first + 1}, '
                         f'and no {MOTION_MIN_FRAMES} clean frames are left in a row')
    return a, b


def _hit_index(keyed: list):
    """The first picked frame where the strike is at HIT_SHARE of its farthest reach: the horizontal distance from the body's middle (the legs, as the strip is centred) to the farthest figure pixel,
    measured without the white, colourless pixels (the speed lines and the spark Google draws are part of the picture and are kept in it, but they are not the arm)."""
    import numpy as np
    reach = []
    for im, box, alpha in keyed:
        px = np.asarray(im.resize((max(1, im.width // 4), max(1, im.height // 4))), dtype='int16')
        figure = (px[:, :, 3] > 40) & ~((px[:, :, :3].min(axis=2) > 200) & (px[:, :, :3].max(axis=2) - px[:, :, :3].min(axis=2) < 30))
        cols = np.nonzero(figure.any(axis=0))[0]
        rows = np.nonzero(figure.any(axis=1))[0]
        if len(cols) == 0:
            reach.append(0)
            continue
        low = figure[int(rows[0] + (rows[-1] - rows[0]) * 0.7):, :]
        lc = np.nonzero(low.any(axis=0))[0]
        mid = (lc[0] + lc[-1]) / 2 if len(lc) else (cols[0] + cols[-1]) / 2
        reach.append(max(abs(cols[0] - mid), abs(cols[-1] - mid)))
    top = max(reach)
    return next(i for i, r in enumerate(reach) if r >= HIT_SHARE * top) if top > 0 else None


def _active_range(frames: list) -> tuple:
    """(first, last) index of the part of a clip where something moves: the standing frames at the start (the same picture as the first) and at the end (the same as the last) are not part of
    a strike that takes one second of a three-second clip. A clip that never settles is whole."""
    from PIL import Image, ImageChops, ImageStat
    small = [Image.open(io.BytesIO(f)).convert('L').resize((64, 64)) for f in frames]
    def moved(a, b):
        return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 255 > ACTIVE_EPSILON
    first = next((i for i, f in enumerate(small) if moved(f, small[0])), 0)
    last = next((i for i in range(len(small) - 1, -1, -1) if moved(small[i], small[-1])), len(small) - 1)
    a, b = max(0, first - 1), min(len(small) - 1, last + 1)
    return (a, b) if b - a + 1 >= MOTION_MIN_FRAMES else (0, len(small) - 1)


# ---- a clip against the drawing it was asked from: the way it faces and its colours (the owner 2026-12-28: a guard walked and struck backwards; a hoodie went grey once a second) ----------------------
MIRROR_SHARE = 0.8                   # the first frame is reversed when it is this much closer to the drawing's mirror than to the drawing (a front view is as close to both) ...
MIRROR_MARGIN = 0.02                 # ... and closer by at least this (mean difference 0..1 of the figure cut to its box) (both ESTIMATES, on synthetic frames)
COLOUR_FAR = 24.0                    # a pixel's colour is not one of the drawing's when it is this far from all of them (half the luma, twice the two colour differences) (ESTIMATE)
COLOUR_SHARE = 0.06                  # the colours of a figure drifted when more than this share of it has colours the drawing has not: a pose shows other PARTS of a costume, not other colours (ESTIMATE)
OUTLIER_MOST = 0.2                   # the frames at an end of a clip that may be left out for their colours: a longer run is the motion, not an outlier
COLOUR_SAMPLE = 1500                 # pixels of a figure compared


def _figure(png: bytes, green: bool = True):
    """The inside of the figure: ((N, 3) RGB, N heights 0 (top) .. 1 (bottom) within the figure), of a frame on the flat green, or (green=False) of a transparent drawing. Edges are left out
    (a key's soft edge is neither colour)."""
    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGB' if green else 'RGBA')
    k = min(1.0, 320 / max(im.size))
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.NEAREST)
    a = np.asarray(im, dtype='float32')
    inside = ~((a[..., 1] > 90) & (a[..., 1] - np.maximum(a[..., 0], a[..., 2]) > 14)) if green else a[..., 3] > 250
    inner = inside.copy()
    inner[1:] &= inside[:-1]
    inner[:-1] &= inside[1:]
    inner[:, 1:] &= inside[:, :-1]
    inner[:, :-1] &= inside[:, 1:]
    rows = np.nonzero(inner)[0]
    height = (rows - rows.min()) / max(1, rows.max() - rows.min()) if len(rows) else rows.astype('float32')
    step = max(1, len(rows) // COLOUR_SAMPLE)
    return a[..., :3][inner][::step], height[::step].astype('float32')


def _pixels(png: bytes, green: bool = True):
    return _figure(png, green)[0]


def _feature(rgb):
    import numpy as np
    y = rgb @ np.array([0.299, 0.587, 0.114], dtype='float32')
    return np.stack([0.5 * y, 2 * 0.564 * (rgb[:, 2] - y), 2 * 0.713 * (rgb[:, 0] - y)], axis=1)


def _palette(rgb):
    import numpy as np
    cells, counts = np.unique((rgb // 16).astype('int16'), axis=0, return_counts=True)
    return _feature((cells[counts >= max(2, len(rgb) // 1000)] * 16 + 8).astype('float32'))


def _foreign(rgb, palette) -> float:
    """The share of the pixels `rgb` whose colour is far from every colour of `palette`."""
    import numpy as np
    if not len(rgb) or not len(palette):
        return 0.0
    f = _feature(rgb)
    near = np.min(((f[:, None, :] - palette[None, :, :]) ** 2).sum(axis=2), axis=1)
    return float((near > COLOUR_FAR ** 2).mean())


def _colour_outliers(decoded: list, base: bytes) -> tuple[int, int]:
    """(at the start, at the end): the frames at the two ends of a clip that keep the colours of the drawing while the rest of the clip has others (Google keeps the picture it was given as the first
    frame, and as the last of a loop, and repaints the figure between). They are not part of the motion. (0, 0) for a clip of one colouring."""
    import numpy as np
    frames = [_pixels(f) for f in decoded]
    if any(not len(p) for p in frames):
        return 0, 0
    means = np.array([_feature(p).mean(axis=0) for p in frames])
    middle = frames[int(np.argmin(((means - np.median(means, axis=0)) ** 2).sum(axis=1)))]
    drawing = _palette(_pixels(base, green=False))
    of_middle, far_middle = _palette(middle), _foreign(middle, drawing)

    def odd(p) -> bool:
        return max(_foreign(p, of_middle), _foreign(middle, _palette(p))) > COLOUR_SHARE and _foreign(p, drawing) < far_middle
    ends = []
    for run in (frames, frames[::-1]):
        n = next((i for i, p in enumerate(run) if not odd(p)), len(run))
        ends.append(n if n <= OUTLIER_MOST * len(run) else 0)
    return ends[0], ends[1]


def _clusters(rgb, height, k: int = 6):
    """The main colours of a figure: (their features, their RGB, the mean height of each, the share of each). Deterministic."""
    import numpy as np
    f = _feature(rgb)
    centres = f[[int(np.argmin(((f - f.mean(axis=0)) ** 2).sum(axis=1)))]]
    while len(centres) < k:
        far = np.min(((f[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2), axis=1)
        if far.max() < (COLOUR_FAR / 2) ** 2:
            break
        centres = np.vstack([centres, f[int(np.argmax(far))]])
    for _ in range(8):
        of = np.argmin(((f[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2), axis=1)
        centres = np.array([f[of == i].mean(axis=0) if (of == i).any() else c for i, c in enumerate(centres)], dtype='float32')
    keep = [i for i in range(len(centres)) if (of == i).any()]
    return (centres[keep], np.array([rgb[of == i].mean(axis=0) for i in keep]), np.array([float(height[of == i].mean()) for i in keep]),
            np.array([float((of == i).mean()) for i in keep]))


def _transfer(frames: list, base: bytes):
    """How the figure's colours of these frames differ from the drawing's, and the change that takes them back: (report, change or None). A repainted part is a colour of the drawing that
    is GONE from the frames and a colour that is not the drawing's in its place (matched by height on the figure and by size): each such colour is shifted to the one it replaced, the same
    for every frame of the motion, so its shading stays. A colour that was ADDED (a glow) replaced nothing: the motion stays as it is."""
    import numpy as np
    want, want_h = _figure(base, green=False)
    pooled = [_figure(f) for f in frames]
    got = np.concatenate([p[0] for p in pooled])
    got_h = np.concatenate([p[1] for p in pooled])
    step = max(1, len(got) // (4 * COLOUR_SAMPLE))
    got, got_h = got[::step], got_h[::step]
    if not len(want) or not len(got):
        return {'drift': None, 'corrected': False}, None
    palette = _palette(want)
    drift = _foreign(got, palette)
    report = {'drift': round(drift, 4), 'corrected': False}
    if drift <= COLOUR_SHARE:
        return report, None
    centres, means, heights, shares = _clusters(got, got_h)
    w_centres, w_means, w_heights, w_shares = _clusters(want, want_h)
    of_got = _palette(got)
    gone = [j for j in range(len(w_centres)) if w_shares[j] >= 0.03 and _foreign(want[np.argmin(((_feature(want)[:, None, :] - w_centres[None]) ** 2).sum(axis=2), axis=1) == j], of_got) > 0.5]
    shifts = np.zeros((len(centres), 3), dtype='float32')
    new = [i for i in range(len(centres)) if _foreign(means[i:i + 1].astype('float32'), palette) > 0]
    for i in new:
        if not gone:
            break
        j = min(gone, key=lambda j: 2 * abs(heights[i] - w_heights[j]) + abs(shares[i] - w_shares[j]))
        shifts[i] = w_means[j] - means[i]
    change = (centres.astype('float32'), shifts)
    after = _foreign(np.clip(got + _shift(got, change), 0, 255).astype('float32'), palette)
    report['after'] = round(after, 4)
    replaced = sum(float(w_shares[j]) for j in gone)
    if not gone or after > COLOUR_SHARE or sum(float(shares[i]) for i in new) > 1.6 * replaced + COLOUR_SHARE:
        report['reason'] = 'the colours of this motion are too far from the drawing to be put back: it is kept as it is, and nothing is bought again'
        return report, None
    report['corrected'] = True
    return report, change


def _shift(rgb, change):
    """What `change` adds to each of these pixels: the shift of the colour it is nearest (blended where two are near)."""
    import numpy as np
    centres, shifts = change
    flat = rgb.reshape(-1, 3)
    out = np.empty_like(flat)
    for n in range(0, len(flat), 65536):
        d = ((_feature(flat[n:n + 65536])[:, None, :] - centres[None]) ** 2).sum(axis=2)
        w = np.exp(-(d - d.min(axis=1, keepdims=True)) / (2 * 12.0 ** 2))
        out[n:n + 65536] = (w / w.sum(axis=1, keepdims=True)) @ shifts
    return out.reshape(rgb.shape)


def _recolour(png: bytes, change) -> bytes:
    """A frame on the flat green with the figure's colours changed; the green is left as it is, and a soft edge takes the change in part."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(png)).convert('RGB'), dtype='float32')
    dom = a[..., 1] - np.maximum(a[..., 0], a[..., 2])
    share = np.where(a[..., 1] > 90, np.clip(1 - (dom - 14) / 22, 0, 1), 1.0)[..., None].astype('float32')
    seen, at = np.unique((a[..., 0] * 65536 + a[..., 1] * 256 + a[..., 2]).astype('int32').ravel(), return_inverse=True)          # each colour of the frame is worked out once, not each pixel
    colours = np.stack([seen >> 16, seen >> 8 & 255, seen & 255], axis=1).astype('float32')
    new = np.clip(a + _shift(colours, change)[at].reshape(a.shape), 0, 255)
    new[..., 1] = np.where(new[..., 1] - np.maximum(new[..., 0], new[..., 2]) > 14, np.maximum(new[..., 0], new[..., 2]) + 8, new[..., 1])          # a changed colour is never keyed out as the ground
    buf = io.BytesIO()
    Image.fromarray(np.rint(a + (new - a) * share).astype('uint8'), 'RGB').save(buf, format='PNG', compress_level=1)
    return buf.getvalue()


def _flip(png: bytes) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.open(io.BytesIO(png)).transpose(Image.FLIP_LEFT_RIGHT).save(buf, format='PNG', compress_level=1)
    return buf.getvalue()


def _reversed(first_png: bytes, base: bytes) -> bool:
    """True when the clip's first frame is the drawing's mirror image and not the drawing: the video turned the character round."""
    import numpy as np
    from PIL import Image

    def cut(im):
        _alpha, box = _alpha_box(im)
        if box is None:
            return None
        a = np.asarray(im.crop(box).resize((64, 64)), dtype='float32') / 255.0
        a[..., :3] *= a[..., 3:]
        return a
    try:
        first = cut(_keyed(first_png, 'first frame'))
    except VideoError:
        return False
    drawing = cut(Image.open(io.BytesIO(base)).convert('RGBA'))
    if first is None or drawing is None:
        return False
    same, mirrored = (float(np.abs(first - d).mean()) for d in (drawing, drawing[:, ::-1]))
    return mirrored < MIRROR_SHARE * same and same - mirrored > MIRROR_MARGIN


RETURNED_SHARE = 0.35                # a strike is back in its stance when a frame differs from the first one by at most this share of what the farthest frame did (ESTIMATE)


def _to_the_stance(frames: list, a: int, b: int) -> int:
    """The last frame of a strike that runs from `a` to `b`: two frames after the figure is FIRST back in its stance, once the arm or leg has been out (most of the widest reach of the clip is
    behind it). A clip that goes on (a bend to the floor after the punch, a second swing) is not played and does not hold the player. `b` when it never comes back."""
    import numpy as np
    small = [_small(f) for f in frames[a:b + 1]]
    far = [float(np.abs(s - small[0]).mean()) for s in small]
    wide = []
    for f in frames[a:b + 1]:
        from PIL import Image
        px = np.asarray(Image.open(io.BytesIO(f)).convert('RGB').resize((96, 96)), dtype='int16')
        cols = np.nonzero((~((px[..., 1] > 90) & (px[..., 1] - np.maximum(px[..., 0], px[..., 2]) > 36))).any(axis=0))[0]
        wide.append(int(cols[-1] - cols[0]) if len(cols) else 0)
    gain, away, reach = max(wide) - wide[0], 0.0, 0
    for i in range(len(far)):
        away, reach = max(away, far[i]), max(reach, wide[i] - wide[0])
        if away > ACTIVE_EPSILON / 4 and reach >= 0.6 * gain and far[i] <= RETURNED_SHARE * away:
            return min(b, max(a + i + 2, a + MOTION_MIN_FRAMES - 1))
    return b


def _webp(strip, quality: int, method: int) -> bytes:
    buf = io.BytesIO()
    strip.save(buf, format='WEBP', quality=quality, alpha_quality=100, method=method)
    return buf.getvalue()


def _from_the_ground(frames: list, label: str) -> list:
    """The part of a get-up clip that is the getting up: from the frame where the figure is lowest to the end. A clip in which it never went down is refused."""
    heights = []
    for f in frames:
        _alpha, box = _alpha_box(_keyed(f, label))
        heights.append(box[3] - box[1] if box else 10 ** 9)
    low = max(i for i, h in enumerate(heights) if h == min(heights))
    if heights[low] > DOWN_SHARE * heights[0]:
        raise VideoError(f'{label}: the character never went down (its lowest height is {heights[low] / heights[0]:.0%} of the standing one, at most {DOWN_SHARE:.0%}): there is no getting up in this clip')
    return frames[low:]


def make_motion(mp4: bytes, *, role: str, motion: str, frames: int | None = None, fps: int | None = None, loop: bool = True, in_place: bool = True, clip: bool = False, base: bytes | None = None) -> Motion:
    """_motion, and leaving end frames out never refuses a paid clip: when the trimmed clip fails a check, the whole clip is judged as it is."""
    how = dict(role=role, motion=motion, frames=frames, fps=fps, loop=loop, in_place=in_place, clip=clip, base=base)
    left_out: list = []                                # what the first try left out: a clip with nothing left out is judged once
    try:
        return _motion(mp4, **how, left_out=left_out)
    except VideoError:
        if not any(left_out):
            raise
        return _motion(mp4, **how, left_out=None)


def _motion(mp4: bytes, *, role: str, motion: str, frames: int | None, fps: int | None, loop: bool, in_place: bool, clip: bool, base: bytes | None, left_out: list | None) -> Motion:
    """The frames of one motion. Every frame is keyed from the green, its figure measured; ONE failing frame rejects the whole motion with the reason (VideoError), the build never draws
    a frame in code. The feet of every frame are put on one line, the body of an `in_place` motion (stand, walk, hit) on one middle, every frame has one size. Four copies of one
    picture are refused (a video that does not move).
    `base`: the drawing the clip was asked from (a transparent PNG). With it a clip that came back reversed is mirrored, end frames that alone keep the drawing's colours are left out, and colours
    that drifted are put back (strip and clip alike). Nothing is bought again for either."""
    from PIL import Image, ImageChops
    label = f'{role} {motion}'
    decoded = decode_frames(mp4)
    seconds = probe_seconds(mp4)
    per = seconds / len(decoded)                       # the time of one decoded frame
    mirrored, trimmed, first_frame = False, (0, 0), decoded[0]
    if base is not None:
        mirrored = _reversed(decoded[0], base)
        if mirrored:
            decoded = [_flip(f) for f in decoded]
        first_frame = decoded[0]                       # the standing figure the clip was asked from: the measure of its size, whatever colours it has
        if left_out is not None:
            trimmed = _colour_outliers(decoded, base)
            left_out.extend(trimmed)
        whole = decoded                                # whether a loop closes is judged on the clip as it was bought
        if any(trimmed):
            decoded = decoded[trimmed[0]:len(decoded) - trimmed[1]]
            seconds = per * len(decoded)
    cycle = find_cycle(decoded, seconds) if loop else None
    pingpong = False
    if cycle:                                          # ONE cycle of the walk or the breath, 12 frames of it: 10-15 a second, not 3
        usable = decoded[cycle[0]:cycle[0] + cycle[1]]
    elif loop and motion == 'idle':                    # a breath with no short cycle: the whole clip, end to end, 8 frames, played forward and back (no seam to jump at)
        usable, pingpong = decoded, True
    elif loop:                                         # no clear cycle: the old way, the whole clip, which must close (the clip was asked with the same picture first and last)
        ends = whole if any(trimmed) else decoded
        gap, inside = _mean_diff(ends[0], ends[-1]), _figure_diff(ends[0], ends[-1], label)
        if gap > LOOP_MAX_DIFF or inside > LOOP_FIGURE_MAX_DIFF:
            raise VideoError(f'{label}: the last frame does not meet the first (mean difference {gap:.1%} of the picture, at most {LOOP_MAX_DIFF:.0%}; {inside:.1%} inside the box of the figure, at most {LOOP_FIGURE_MAX_DIFF:.0%}): the loop would jump ({BASIS})')
        usable = decoded[:-1] if len(decoded) > 2 and not trimmed[1] else decoded          # the last frame is the first again: it is played once, not twice
    else:
        c0, c1 = _clean_start(decoded, label)          # the frames at the start where a blow comes in from the side are cut, and a later bad frame with what follows or precedes it
        if motion == 'get-up':
            usable = _from_the_ground(decoded[c0:c1], label)
        else:
            a, b = _active_range(decoded[c0:c1])
            if motion in STRIKE_MOTIONS:
                b = _to_the_stance(decoded[c0:c1], a, b)
            usable = decoded[c0 + a:c0 + b + 1]
    if len(usable) < MOTION_MIN_FRAMES:
        raise VideoError(f'{label}: the video has {len(usable)} usable frames, {MOTION_MIN_FRAMES} are needed')
    colour = None
    if base is not None:
        colour, change = _transfer(usable, base)
        if change is not None:
            start = next(i for i, f in enumerate(decoded) if f is usable[0])
            decoded[start:start + len(usable)] = usable = [_recolour(f, change) for f in usable]
    span = per * len(usable)                           # seconds the picked frames cover: the motion plays at this speed, not faster
    frames = min(frames or (MOTION_CYCLE_FRAMES if cycle else MOTION_MIN_FRAMES if pingpong else min(MOTION_MAX_FRAMES, max(MOTION_MIN_FRAMES, round(span * MOTION_FRAMES_PER_SECOND)))), len(usable))
    fps = fps or (RUN_PLAY_FPS if cycle and motion == 'run' else None)
    fps = fps or (CYCLE_PLAY_FPS if cycle else MOTION_MIN_FRAMES if pingpong else max(1, round(frames / span)))
    picked = _pick(usable, frames)
    keyed = []
    for i, f in enumerate(picked):
        im = _keyed(f, f'{label} frame {i + 1} of {frames}')
        alpha, box = _alpha_box(im)
        if box is None or alpha.histogram()[255] / (im.width * im.height) < MIN_FIGURE:
            raise VideoError(f'{label} frame {i + 1} of {frames} is empty: less than {MIN_FIGURE:.0%} of it is the character')
        if box[0] <= EDGE or box[1] <= EDGE or box[2] >= im.width - EDGE or box[3] >= im.height - EDGE:
            raise VideoError(f'{label} frame {i + 1} of {frames}: the character touches the edge of the picture (box {box} of {im.width}x{im.height}): a frame cut off')
        keyed.append((im, box, alpha))
    # one size for the whole motion: the video's own frame size, then the figure's union box
    w, h = keyed[0][0].size
    feet = [b[3] / h for _, b, _ in keyed]
    foot_spread = max(feet) - min(feet)
    # the feet line: every frame is moved so that its lowest figure pixel is on the lowest line of the motion (the figure may jump: a jump motion keeps its own heights, so the line is the median)
    base_y = max(b[3] for _, b, _ in keyed)            # every frame stands on the same line, a jump and a fall too: the game moves the character up (g.y), the strip never also lifts it (review of #905, 7)
    centres = []
    for im, box, alpha in keyed:
        low = alpha.crop((0, int(box[1] + (box[3] - box[1]) * 0.7), w, box[3]))      # the legs: the lowest 30% of the figure
        lb = low.getbbox()
        centres.append(((lb[0] + lb[2]) / 2) if lb else (box[0] + box[2]) / 2)
    mid = sorted(centres)[len(centres) // 2]
    placed = []
    for (im, box, alpha), c in zip(keyed, centres):
        dx = round(mid - c) if in_place else 0
        dy = round(base_y - box[3])
        canvas = Image.new('RGBA', (w + 2 * w // 2, h + 2 * h // 2), (0, 0, 0, 0))
        canvas.paste(im, (w // 2 + dx, h // 2 + dy))
        placed.append(canvas)
    union = None
    for cv in placed:
        _a, b = _alpha_box(cv)
        union = b if union is None else (min(union[0], b[0]), min(union[1], b[1]), max(union[2], b[2]), max(union[3], b[3]))
    crops = [cv.crop(union) for cv in placed]
    masks = [c.getchannel('A').point(lambda a: 255 if a > 40 else 0) for c in crops]
    area = masks[0].width * masks[0].height
    most = max(ImageChops.difference(a, b).histogram()[255] / area for i, a in enumerate(masks) for b in masks[i + 1:])
    if most < MIN_MOVE:
        raise VideoError(f'{label}: the {len(masks)} frames are the same picture: the two that differ most differ in {most:.2%} of the box, at least {MIN_MOVE:.0%} ({BASIS})')
    data, quality, fw, fh = b'', None, 0, 0
    for side in STRIP_SIDES:                          # the largest picture that fits, then the best quality that fits
        k = min(1.0, min(side, FRAME_MAX_SIDE) / max(crops[0].size))
        fw, fh = max(1, round(crops[0].width * k)), max(1, round(crops[0].height * k))
        strip = Image.new('RGBA', (fw * len(crops), fh), (0, 0, 0, 0))
        for i, c in enumerate(crops):
            strip.paste(c.resize((fw, fh), Image.LANCZOS) if k < 1 else c, (i * fw, 0))
        for quality in STRIP_WEBP_QUALITIES:
            data = _webp(strip, quality, STRIP_SEARCH_METHOD)          # a fast encode leaves out what is far too big ...
            if len(data) <= STRIP_MAX_BYTES * STRIP_SLOW_MARGIN:       # ... and what fits or nearly fits is decided by the slowest encode, which is the smallest
                data = min((_webp(strip, quality, 6), data), key=len)
            if len(data) <= STRIP_MAX_BYTES:
                break
        if len(data) <= STRIP_MAX_BYTES:
            break
    if len(data) > STRIP_MAX_BYTES:
        raise VideoError(f'{label}: the strip is {len(data)} bytes at the smallest size ({STRIP_SIDES[-1]} px) and the lowest quality ({STRIP_WEBP_QUALITIES[-1]}) tried, at most {STRIP_MAX_BYTES}')
    src_h = union[3] - union[1]
    ax = min(1.0, max(0.0, (w // 2 + (round(mid - centres[0]) if in_place else 0) + centres[0] - union[0]) / (union[2] - union[0])))
    ref_h = _standing_height(first_frame, keyed)
    hit = _hit_index(keyed) if (motion in STRIKE_MOTIONS or motion.startswith(MV.MOVE_PREFIX)) and not loop else None
    mp4, box, clip_s, missing = None, None, 0.0, None
    if clip:
        n = len(usable)
        sequence = list(range(n)) + (list(range(n - 2, 0, -1)) if pingpong else [])
        clip_s = (2 * (len(crops) - 1) if pingpong else len(crops)) / fps
        placements = [((round(mid - c) if in_place else 0), round(base_y - b[3]), b[3]) for (_im, b, _a), c in zip(keyed, centres)]
        start = next(i for i, f in enumerate(decoded) if f is usable[0])
        try:
            mp4, box = cut_clip(decoded[start:start + n], _pick(list(range(n)), frames), placements, union, placed[0].size, sequence, clip_s, label)
        except VideoError as exc:          # the strip is good: it plays, and the report says why there is no clip
            missing = str(exc)[:200]
    return Motion(clip=mp4, clip_box=box, clip_s=round(clip_s, 4), clip_missing=missing, strip=data, frames=len(crops), fw=fw, fh=fh, fps=fps, loop=loop, src_h=src_h, ax=round(ax, 4), ref_h=ref_h, pp=pingpong, hit=hit,
                  report={'role': role, 'motion': motion, 'frames': len(crops), 'fw': fw, 'fh': fh, 'fps': fps, 'src_h': src_h, 'ax': round(ax, 4), 'ref_h': ref_h, 'cycle': ({'start': cycle[0], 'frames': cycle[1], 'seconds': round(cycle[1] * per, 2)} if cycle else None), 'pingpong': pingpong, 'hit_frame': hit, 'webp_quality': quality, 'strip_bytes': len(data), 'clip_seconds_played': round(span, 2), 'foot_spread': round(foot_spread, 4), 'most_different': round(most, 4), 'basis': BASIS,
                          **({'mirrored': mirrored, 'colour': {**colour, 'end_frames_left_out': list(trimmed)}} if base is not None else {})})


def _standing_height(first_png: bytes, keyed: list) -> int:
    """The standing figure's height in this clip's own pixels: the figure of the clip's first frame (the picture the clip was asked from), else the median figure height of the frames kept."""
    try:
        _alpha, box = _alpha_box(_keyed(first_png, 'first frame'))
        if box is not None:
            return max(1, box[3] - box[1])
    except VideoError:
        pass
    heights = sorted(b[3] - b[1] for _im, b, _a in keyed)
    return max(1, heights[len(heights) // 2])


# ---- consistency of a character's motions (games plan 1א, 2026-12-30) -----------------------------------------------------------------------------------
# Every motion of a role against its standing one, measured twice and kept apart (plan principle 1):
#   source   the pictures themselves, in the clip's own pixels against the standing figure of the clip (ref_h): is the figure as tall and as wide, does its middle
#            or its feet wander between the frames of a motion that stays in place, are its colours the drawing's. A finding here is a defect of the clip: it is
#            reported, the code does not blur it.
#   display  what studio.js drawMotion draws for a character of height 1 standing at (0, 0) (the same formula: height h * src_h / (ref_h || motionRef), the
#            frame's point ax at x, the frame's bottom on y): is the figure drawn as tall as the standing one, with its legs and feet where the standing one's are.
#            A finding here with a clean source is a defect of the code or of the numbers game_motion wrote (ax, ref_h, src_h).
# The targets are the plan's initial ones, not measured on real players. Nothing is refused by them: this is a measure in the report.
CONSISTENCY_HEIGHT = 0.05            # the figure's height within this share of the standing one's
CONSISTENCY_ANCHOR = 0.02            # its legs' middle and its feet within this share of the standing height of where the standing one's are
CONSISTENCY_EXEMPT = frozenset({'jump', 'crouch', 'fall', 'get-up'})          # their height and place change by nature (the plan names jump, crouch and fall; a get-up starts where the fall ends)
CONSISTENCY_BASIS = 'games plan 1א (2026-12-30): initial targets, not measured on real players'


def _strip_figures(strip: bytes, frames: int, fw: int, fh: int) -> list:
    """Per frame of a strip: (box (x0, y0, x1, y1) of the figure, alpha above 40, in frame pixels; the middle of its legs, the lowest 30%; its pixels' RGB) or None for an empty frame."""
    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(strip)).convert('RGBA')
    if im.size != (fw * frames, fh):
        raise VideoError(f'the strip is {im.size[0]}x{im.size[1]}, its entry says {frames} frames of {fw}x{fh}')
    a = np.asarray(im)
    out = []
    for i in range(frames):
        f = a[:, i * fw:(i + 1) * fw]
        on = f[..., 3] > 40
        if not on.any():
            out.append(None)
            continue
        ys, xs = np.nonzero(on)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        legs = xs[ys >= y0 + 0.7 * (y1 - y0)]
        out.append(((int(xs.min()), y0, int(xs.max()) + 1, y1), (float(legs.min()) + float(legs.max()) + 1) / 2, f[on][:, :3].astype('float32')))
    return out


def _median(values: list) -> float:
    s = sorted(values)
    return (s[(len(s) - 1) // 2] + s[len(s) // 2]) / 2


def _motion_measure(motion: str, e: dict, strip: bytes, ref_of_role: float) -> dict:
    """The measures of one motion (shares of its own standing height), source and display."""
    import numpy as np
    figs = _strip_figures(strip, e['frames'], e['fw'], e['fh'])
    if any(f is None for f in figs):
        raise VideoError(f'{motion}: frame {figs.index(None) + 1} of its strip is empty')
    fw, fh, k = e['fw'], e['fh'], e['src_h'] / e['fh']          # clip pixels per strip pixel
    ref = e.get('ref_h') or 0
    first = motion not in IN_PLACE                                # a motion that may travel: where it starts is what meets the motion before it
    pick = (lambda xs: xs[0]) if first else _median
    hs, ws = [b[3] - b[1] for b, _c, _p in figs], [b[2] - b[0] for b, _c, _p in figs]
    legs, gaps = [c for _b, c, _p in figs], [fh - b[3] for b, _c, _p in figs]
    src = {'height': _median(hs) * k / ref if ref else None, 'width': _median(ws) * k / ref if ref else None,
           'centre_drift': (max(legs) - min(legs)) * k / ref if ref and not first else None, 'foot_drift': (max(gaps) - min(gaps)) * k / ref if ref else None,
           'pixels': np.concatenate([p for _b, _c, p in figs])}
    hh = e['src_h'] / (ref or ref_of_role)                        # drawMotion: the frame's height for a character of height 1
    dw, ax = hh * fw / fh, (0.5 if e.get('ax') is None else e['ax'])
    shown = {'height': pick(hs) / fh * hh, 'width': pick(ws) / fh * hh, 'centre': -dw * ax + pick(legs) / fw * dw, 'feet': -min(gaps) / fh * hh}
    return {'source': src, 'display': shown}


def consistency(motions: dict, strips: dict) -> dict:
    """The consistency of every role's motions against its standing one. `motions`: art.motions ({role: {motion: entry}}); `strips`: {path: the strip's bytes}.
    Returns {'basis', 'targets', 'roles': {role: {motion: {'source': {...}, 'display': {...}, 'exempt': bool, 'findings': [...]}}}, 'source_defects', 'display_defects'}.
    A role with no 'idle' is measured against the standing figure of each clip (source) and is not measured on the screen (display needs the standing motion)."""
    out = {'basis': CONSISTENCY_BASIS, 'targets': {'height': CONSISTENCY_HEIGHT, 'anchor': CONSISTENCY_ANCHOR, 'colour': COLOUR_SHARE, 'exempt': sorted(CONSISTENCY_EXEMPT)},
           'roles': {}, 'source_defects': 0, 'display_defects': 0}
    for role, by in motions.items():
        first = by.get('idle') or by.get('walk') or next(iter(by.values()), None)
        ref_of_role = first['src_h'] if first else 1                # studio.js motionRef
        try:
            got = {m: _motion_measure(m, e, strips[e['path']], ref_of_role) for m, e in by.items()}
        except (VideoError, KeyError, OSError, ValueError) as exc:
            out['roles'][role] = {'error': f'not measured: {exc}'}
            logging.getLogger('omni.game_motion').warning('motion consistency of %s not measured: %s', role, exc)
            continue
        stand = got.get('idle')
        palette = _palette(stand['source']['pixels']) if stand else None
        rows = {}
        for m, g in got.items():
            s, d, exempt = g['source'], g['display'], m in CONSISTENCY_EXEMPT
            row = {'source': {}, 'display': {}, 'exempt': exempt, 'findings': []}
            base = stand['source'] if stand and stand['source']['height'] else {'height': 1.0, 'width': None}
            if s['height'] is not None:
                row['source'].update(height=round(s['height'] / base['height'], 4), width=round(s['width'] / (base['width'] or s['width']), 4))
            if s['centre_drift'] is not None:
                row['source']['centre_drift'] = round(s['centre_drift'], 4)
            if s['foot_drift'] is not None:
                row['source']['foot_drift'] = round(s['foot_drift'], 4)
            if palette is not None and m != 'idle':
                row['source']['colour_drift'] = round(_foreign(s['pixels'][::max(1, len(s['pixels']) // COLOUR_SAMPLE)], palette), 4)
            if stand:
                sd, unit = stand['display'], stand['display']['height']
                row['display'] = {'height': round(d['height'] / unit, 4), 'width': round(d['width'] / sd['width'], 4), 'centre': round((d['centre'] - sd['centre']) / unit, 4),
                                  'feet': round((d['feet'] - sd['feet']) / unit, 4)}
            checks = [('source', 'height', lambda v: abs(v - 1) > CONSISTENCY_HEIGHT, not exempt), ('source', 'centre_drift', lambda v: v > CONSISTENCY_ANCHOR, not exempt),
                      ('source', 'foot_drift', lambda v: v > CONSISTENCY_ANCHOR, not exempt), ('source', 'colour_drift', lambda v: v > COLOUR_SHARE, True),
                      ('display', 'height', lambda v: abs(v - 1) > CONSISTENCY_HEIGHT, not exempt), ('display', 'centre', lambda v: abs(v) > CONSISTENCY_ANCHOR, not exempt),
                      ('display', 'feet', lambda v: abs(v) > CONSISTENCY_ANCHOR, not exempt)]
            for side, name, bad, judged in checks:
                v = row[side].get(name)
                if judged and v is not None and bad(v):
                    row['findings'].append(f'{side} {name} {v}')
                    out[f'{side}_defects'] += 1
            if s['height'] is None:
                row['source']['not_measured'] = 'the entry has no ref_h (a game made before it was written): the clip has no standing height to measure against'
            rows[m] = row
        out['roles'][role] = rows
    return out


def _figure_diff(a_png: bytes, b_png: bytes, label: str = 'loop check') -> float:
    """The mean difference (0..1) between two frames inside the box that holds the figure of either (the green round it is the same in both and says nothing): a walk that ends mid-step is a small share of the picture and a large one of the figure."""
    from PIL import Image, ImageChops, ImageStat
    boxes = []
    for which, png in (('frame 1', a_png), ('last frame', b_png)):
        _alpha, box = _alpha_box(_keyed(png, f'{label} {which}'))
        if box is None:
            raise VideoError('the first or last frame of the loop has no figure')
        boxes.append(box)
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    a, b = (Image.open(io.BytesIO(x)).convert('RGB').crop(box) for x in (a_png, b_png))
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / (3 * 255)


def _mean_diff(a_png: bytes, b_png: bytes) -> float:
    from PIL import Image, ImageChops, ImageStat
    a, b = Image.open(io.BytesIO(a_png)).convert('RGB'), Image.open(io.BytesIO(b_png)).convert('RGB')
    if a.size != b.size:
        raise VideoError(f'the first frame is {a.size} and the last {b.size}')
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / (3 * 255)


_START = re.compile(b'\x00\x00\x01')


def _annexb_nals(raw: bytes) -> list:
    marks = [m.start() for m in _START.finditer(raw)]
    return [raw[a + 3:(marks[i + 1] if i + 1 < len(marks) else len(raw))].rstrip(b'\x00') for i, a in enumerate(marks)]


def platform_mp4(mp4: bytes, *, seconds: float, label: str = 'video', max_bytes: int = BG_MAX_BYTES, crfs: tuple = BG_CRFS) -> bytes:
    """The MP4 in the layout the platform carries (section_library.hero_video: ONE layout, H.264 baseline/main, no B-frames, no sound, at most 2 MB, 10 s and 720p; a file in another layout is
    refused by repository_assets). ffmpeg re-encodes to an Annex B stream (main profile, one slice a frame, no B-frames, even frame times, at most 1280x720, the first crf that fits the size),
    its NAL units are cut apart here and written by hero_video.write; hero_video.check must then accept the file. VideoError with the reason otherwise."""
    from .section_library import hero_video as HV
    for crf in crfs:
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, 'in.mp4'), os.path.join(d, 'out.h264')
            with open(src, 'wb') as f:
                f.write(mp4)
            _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-vf', f'fps={BG_FPS},scale=w=if(gt(iw\\,ih)\\,min(1280\\,iw)\\,min(720\\,iw)):h=if(gt(iw\\,ih)\\,min(720\\,ih)\\,min(1280\\,ih)):force_original_aspect_ratio=decrease:force_divisible_by=2',
                  '-c:v', 'libx264', '-profile:v', 'main', '-pix_fmt', 'yuv420p', '-bf', '0', '-refs', '1', '-g', '48', '-crf', str(crf), '-threads', '1',
                  '-x264-params', 'slices=1:aud=0:scenecut=0:cabac=1', '-f', 'h264', dst])
            with open(dst, 'rb') as f:
                raw = f.read()
        sps = pps = None
        samples, sync = [], []
        for nal in _annexb_nals(raw):
            kind = nal[0] & 0x1f if nal else 0
            if kind == 7 and sps is None:
                sps = nal
            elif kind == 8 and pps is None:
                pps = nal
            elif kind in (1, 5):
                first, _t = HV._slice_head(memoryview(nal))
                if first == 0 or not samples:
                    samples.append([])
                    if kind == 5:
                        sync.append(len(samples))
                samples[-1].append(len(nal).to_bytes(4, 'big') + nal)
        if sps is None or pps is None or not samples or sync[:1] != [1]:
            raise VideoError(f'{label}: the re-encoded video has no picture, parameter set or first key frame')
        payload = [b''.join(x) for x in samples]
        data = HV.write({'timescale': BG_FPS * 1000, 'runs': [(len(payload), 1000)], 'sync': sync, 'sizes': [len(x) for x in payload], 'sps': sps, 'pps': pps, 'payload': b''.join(payload)})
        if len(data) <= max_bytes:
            try:
                HV.check(data)
            except HV.VideoRefused as exc:
                raise VideoError(f'{label}: the platform does not carry this video: {exc.reason}') from exc
            return data
    raise VideoError(f'{label}: the video does not fit {max_bytes} bytes even at the lowest quality tried (crf {crfs[-1]}); {seconds:.1f} s long')


def make_live_background(mp4: bytes, *, stage: int) -> LiveBackground:
    """A background that moves: the MP4 with no sound track, a poster, and the proof that it loops (the last frame meets the first: mean difference at most LOOP_MAX_DIFF). A video that is
    too long, too big or does not loop is refused (VideoError); the stage then keeps its drawn picture."""
    label = f'stage {stage + 1} background'
    if not mp4:
        raise VideoError(f'{label}: the video is empty')
    seconds = probe_seconds(mp4)
    if not 0 < seconds <= BG_MAX_SECONDS + 0.1:          # the container's duration is a hair over the frames' (a 10 s clip reads 10.01)
        raise VideoError(f'{label}: the video is {seconds:.1f} s, at most {BG_MAX_SECONDS:.0f} s')
    frames = decode_frames(mp4)
    if len(frames) < 2:
        raise VideoError(f'{label}: the video has {len(frames)} frame')
    diff = _mean_diff(frames[0], frames[-1])
    if diff > LOOP_MAX_DIFF:
        raise VideoError(f'{label}: the last frame does not meet the first (mean difference {diff:.1%}, at most {LOOP_MAX_DIFF:.0%}): the loop would jump ({BASIS})')
    clean = platform_mp4(mp4, seconds=seconds, label=label)
    return LiveBackground(mp4=clean, poster=frames[0], seconds=seconds, loop_diff=diff,
                          report={'stage': stage, 'seconds': round(seconds, 2), 'loop_diff': round(diff, 4), 'bytes': len(clean), 'basis': BASIS})


# ---- what is asked of the provider -----------------------------------------------------------------------------------------------------------------------
MOTIONS = {
    'hero': ('idle', 'walk', 'strike-a', 'strike-b', 'jump', 'hit', 'win'),
    'enemy': ('idle', 'walk', 'attack', 'hit'),
    'boss': ('idle', 'walk', 'attack', 'special', 'hit', 'fall'),
    'npc': ('idle', 'walk'),
}
# The clips a game can do without when the character is not declared a person, bought after every other clip (the backgrounds too): until the owner asked for everything in video (2026-12-23) these
# characters showed their still picture in these states, so when the room, the money or the time ends it is these that are missing.
LATER = frozenset({('enemy', 'idle'), ('boss', 'idle'), ('npc', 'walk'), ('npc', 'idle')})
ALIVE = ('idle', 'walk')                              # a sprite that is no character (an obstacle, a prop) and moves its own body (game_moves: "alive"): a creature, an animal, a vehicle
LOOPING = frozenset({'idle', 'walk', 'run'})                 # the others play once and stop on their last frame
IN_PLACE = frozenset({'idle', 'walk', 'run', 'hit', 'win', 'block', 'crouch'})   # the body stays on one middle; a strike, a jump and a fall are allowed to travel in the frame
SPORT = ('football', 'soccer', 'basketball', 'tennis', 'baseball', 'volleyball', 'rugby', 'hockey', 'כדורגל', 'כדורסל', 'טניס', 'בייסבול', 'כדורעף', 'רוגבי', 'הוקי')
SPORT_STRIKES = {'strike-a': 'kicks the ball with a full swing of the leg', 'strike-b': 'throws or hits the ball with both arms'}
STRIKES = {'strike-a': 'attacks with a fast strike of the right arm', 'strike-b': 'attacks with a second, different strike (a sweep of the left arm)'}
DESCRIBE = {
    'idle': 'stands and breathes, a small relaxed movement, then returns to exactly the first pose',
    'walk': 'walks in place to the right, a full walk cycle that ends exactly where it began',
    'jump': 'crouches, jumps up, reaches the highest point and lands',
    'hit': 'is hit, reels back and recovers to the standing pose',
    'win': 'celebrates a win with both arms up',
    'attack': 'attacks with a strong, readable strike',
    'special': 'performs a big special attack, a clear wind-up and a strike',
    'fall': 'is defeated and falls to the ground',
}


def genre_of(text: str, fight: bool | None = None) -> str:
    """'fight' for a fighting game with a roster (game_roster.is_fight), 'sport' when the game's request names a ball sport (so the strikes are a kick and a throw), else 'action'. A keyword guess, said so in the report: it is not read from the model."""
    if R.is_fight(text) if fight is None else fight:          # `fight`: what the build decided (builder._fight), when it did
        return 'fight'
    t = (text or '').lower()
    return 'sport' if any(w in t for w in SPORT) else 'action'


def _for_a_person(look, is_person: bool, *texts: str) -> tuple:
    """(cartoon only, texts): a request that shows a person (the customer's photo, or a drawing made from it) takes no realistic word in from the game's description or the model's: game_look.for_a_person, as #907 does for the pictures."""
    if not is_person:
        return False, texts
    from .game_look import for_a_person
    return for_a_person(look, *texts)


def _keep_the_look(look, cartoon_only: bool) -> str:
    """The sentence of game_look.LOOKS[look]['keep'] (the same one scripts/google_video_sample.py ends its clips with): the clip keeps the look the customer asked for (#907). Without a look, or for a request
    that shows a person and is held to a cartoon, nothing: the text is then the one before."""
    from .game_look import LOOKS
    return '' if cartoon_only or look not in LOOKS else LOOKS[look]['keep']


def _cartoon_line(cartoon_only: bool) -> str:
    """The line that ends a picture request about a person (game_look.CARTOON_ONLY), the same as the pictures of #907."""
    from .game_look import CARTOON_ONLY
    return '\n' + CARTOON_ONLY if cartoon_only else ''


# The owner 2026-12-23, from a game he played: the hero's staff vanished while walking, and a four-legged creature has to walk as one.
SAME_COLOURS = ('The colours of the character stay exactly those of the first frame, under the same lighting, in every frame: no glow, aura, fire, sparks, light or other effect is added '
                'to it unless the game asks for one. It faces the same way as in the first frame, and every strike and kick goes toward the side it faces.')
STEADY = ('Whatever the character holds stays in the same hand in every frame: it never disappears, never appears and never changes hands. '
          'A four-legged creature stays on all four legs and walks on four legs, never upright.')


ALIVE_DESCRIBE = {
    'idle': 'stays where it is with a small natural movement of its own, then returns to exactly the first pose',
    'walk': 'moves to the right in place the way such a thing moves (its legs step, its wings beat or its wheels turn), a full cycle that ends exactly where it began',
}


def motion_words(motion: str, genre: str, what: str | None = None) -> str:
    """What the character is asked to do in this motion."""
    return what or (R.GENRES[genre]['describe'] if genre in R.GENRES else SPORT_STRIKES if genre == 'sport' else STRIKES).get(motion) or DESCRIBE.get(motion) or motion


def motion_prompt(look: str, kind: str, motion: str, genre: str, english: str, *, cartoon_only: bool = False, keep: str = '', what: str | None = None) -> str:
    what = motion_words(motion, genre, what)
    return (f'A short animation for the 2D game "{english}". The first frame is the character of the game: {look}. Keep the SAME character in every frame: the same face, outfit, colours, proportions '
            f'and drawing style. {SAME_COLOURS} {STEADY} The character {what}. A fixed camera, the whole character in the picture at one size, the feet on the same ground, on a flat pure green (0,255,0) background, '
            'no shadow on the ground and no line on the ground, no text, nothing in the green. ONLY this character is in the picture: no other person, no other body part, no blood, nothing enters '
            'from any edge. The whole character, hands and feet included, stays inside the picture with a wide empty green margin on both sides at every moment.' + (' ' + keep if keep else '') + _cartoon_line(cartoon_only))


def background_prompt(moving: str, english: str, *, cartoon_only: bool = False, keep: str = '') -> str:
    return (f'A seamless loop for the 2D game "{english}": the first frame is the background of one stage and it is also the last frame. A fixed camera that does not move or zoom. Only this moves: '
            f'{moving}. The ground and the walking line stay exactly where they are in the picture. Nothing new enters the picture and nothing leaves it; at the end everything is back where it began.' + (' ' + keep if keep else '') + _cartoon_line(cartoon_only))


def _as_png(data: bytes) -> bytes:
    """The same picture as PNG (a stage is stored as WebP); the stored file is not touched."""
    from PIL import Image
    if data.startswith(b'\x89PNG'):
        return data
    out = io.BytesIO()
    with Image.open(io.BytesIO(data)) as im:
        im.convert('RGB').save(out, format='PNG')
    return out.getvalue()


def _on_green(png: bytes, ratio=(16, 9)) -> bytes:
    """The first picture of a motion: the character's transparent sprite on the flat green the video is asked on, in the shape of the clip (16:9 for a character, as #904 asks its clips), as large as 34% of
    the width and 70% of the height with the feet at 88% of the height: a wide empty margin on every side (the real clips cut a punch at the edge of a picture the figure filled), and no
    ground line (Google keeps one that the first picture has)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGBA')
    box = im.getchannel('A').point(lambda a: 255 if a > 40 else 0).getbbox()
    if box:
        im = im.crop(box)
    h = 720
    w = h * ratio[0] // ratio[1]
    k = min(0.34 * w / im.width, 0.70 * h / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    base = Image.new('RGBA', (w, h), (0, 255, 0, 255))
    base.alpha_composite(im, ((w - im.width) // 2, int(0.88 * h) - im.height))
    buf = io.BytesIO()
    base.convert('RGB').save(buf, format='PNG')
    return buf.getvalue()


MOTION_PATH = 'assets/148ai-motion-{role}-{motion}.webp'
LIVE_PATH = 'assets/148ai-live-{n}.mp4'


def _role_name(*parts) -> str:
    """The provider's role (a build pays once per role): lowercase letters, digits and dashes, at most 64."""
    return re.sub(r'[^a-z0-9]+', '-', '-'.join(str(x).lower() for x in parts)).strip('-')[:64] or 'clip'


RETRY_CODES = ('timeout', 'unusable')            # the provider says: ask the same role again, nothing is paid twice
RETRIES = 2
RATE_WAIT_S = 20.0                  # a request refused by the rate limit charged nothing: it is asked again after this long, then twice this (an estimate)
RATE_BUDGET_S = 180.0               # the step's own waiting on a rate limit that does not lift (no new clip went through since), over the rounds of one build run; the provider adapter's own waits before it reports a refusal are not in it. Once a refusal finds it used up, no new clip is asked in that round (an estimate)
NO_CLIPS_AGREED = 'no motion clips of the person in the photo: the answer on the screen does not include clips (photo_consent)'
NO_VENICE_KEY = 'VENICE_API_KEY1 is missing: nothing was sent to Venice'          # a character clip of a trial without its key (the build-level sentence: game_lines.NO_CHARACTER_KEY)
NOT_REACHED = 'not asked in this round: the money planned for it was not spent (a later round or a continued build may ask)'          # never the video cap: the cap does not stand in its way
OPEN = 'open'                        # in a row of motions_failed / live_failed: nothing was bought, or what was bought has not come back yet; a later round or a build that continues asks again


def motions_for(kind, genre: str) -> tuple:
    """The motions of a character of this kind: MOTIONS, or the genre's own row in game_roster.GENRES (a fighting game: one set for every fighter, whoever plays it)."""
    if genre in R.GENRES and kind != 'npc':                 # a non-player character is no fighter: its own two motions, in every genre
        return R.fight_motions() if kind in R.GENRES[genre]['kinds'] else ()
    return MOTIONS.get(kind or '', ())


def worst_case_chars(motions: int, loops: int) -> int:
    """The most the repository text of `motions` strips and `loops` live backgrounds can take: every one at its byte cap, in base64 (a third larger)."""
    return motions * -(-STRIP_MAX_BYTES * 4 // 3) + loops * -(-BG_MAX_BYTES * 4 // 3)


KIND_RANK = {'hero': 0, 'enemy': 1, 'boss': 2, 'npc': 3}
MOTION_RANK = {m: i for i, m in enumerate(('walk', 'idle', 'strike-a', 'hit', 'strike-b', 'jump', 'win', 'attack', 'special', 'fall'))}      # a game with nobody declared a person (game_moves.PRIORITY for one with)
REPAIR_PICTURES = 5                  # pictures a repair round may still add (measured by the review of #905: 5 new drawings take 8,389,669 characters of a game with 23 clips): their room is kept
MAX_SPRITE_CHARS_BYTES = 160_000     # game_studio_art.MAX_SPRITE_BYTES, the cap of one carried picture (not imported: that module needs the image libraries at import)


def _trial_order(jobs: list, who, kinds: dict, trial, done, needed=(), early=()) -> list:
    """The motions a trial provider buys, in buying order: the hero's (`who`: `trial` first, also the ones his kind does not have, then the rest of his base ones),
    then everybody else's walk and everybody's run (nobody slides), then the hero's extra moves (the wider set and his own moves), and the rest.
    `needed` (OMNI_GAME_BUTTONS): the motions the customer's action buttons need; they come before the hero's other ones, and none of them is an extra."""
    jobs = list(jobs)
    if who is not None:
        have = {j[3] for j in jobs if j[1] == who}
        jobs += [('motion', who, kinds.get(who), m) for m in trial if m not in have and (who, m) not in done]

    def key(j):
        _what, role, kind, motion = j
        if role == who:
            extra = motion not in trial and motion not in needed and (motion.startswith(MV.MOVE_PREFIX) or (motion in MV.EXTRA and motion not in MOTIONS.get(kind, ())))
            return (2 if extra else 0, trial.index(motion) if motion in trial else len(trial) + (0 if motion in needed else 100) + MV.rank(motion), 0, 0, motion)
        if (role, motion) in early and motion not in ('walk', 'run'):          # a move the brief asked a boss for (game_motion_plan): right after the walks
            return (1, 2, MV.rank(motion), KIND_RANK.get(kind, 9), role)
        return (1 if motion in ('walk', 'run') else 3, {'walk': 0, 'run': 1}.get(motion, 2), MV.rank(motion), KIND_RANK.get(kind, 9), role)
    return sorted(jobs, key=key)


def _with_loops(jobs: list, loops: list, who, trial, first_stage) -> tuple[list, set]:
    """Where the moving backgrounds stand in a trial's buying order (the owner 2026-12-27: one cap for all video). The loop of the FIRST moving stage comes right after the two main characters:
    the hero's trial motions and the walk and run of the first other character. So characters cannot take all the money before a background is bought, and backgrounds cannot take it before
    the main characters move. Every other loop comes after every character clip: (jobs in buying order, those other loops)."""
    rival = next((j[1] for j in jobs if j[1] != who), None)
    head = [j for j in jobs if (j[1] == who and j[3] in trial) or (j[1] == rival and j[3] in ('walk', 'run'))]
    first = [j for j in loops if j[1] == first_stage]
    others = [j for j in loops if j[1] != first_stage]
    return head + first + [j for j in jobs if j not in head] + others, set(others)


def _fit_in_room(jobs: list, room: int) -> tuple[list, list, int]:
    """The jobs, in the order given, that fit in `room` characters at their worst case; the first that does not fit and every job after it are left out (a lower priority never takes the place of a higher one)."""
    kept, used = [], 0
    for i, job in enumerate(jobs):
        cost = worst_case_chars(1, 0) if job[0] == 'motion' else worst_case_chars(0, 1)
        if used + cost > room:
            return kept, jobs[i:], used
        kept.append(job)
        used += cost
    return kept, [], used


def clip_price(studio, seconds: int = 3) -> Decimal | None:
    """What one character clip is quoted at with this studio (the provider's own length and price for a capped one), or None when it cannot be said."""
    provider = getattr(studio, 'provider', None)
    if getattr(provider, 'trial_motions', None):
        return provider.clip_price.usd_per_second * provider.clip_seconds
    return R.clip_usd(studio, seconds)


def room_chars(art, limit: int | None = None) -> int:
    """What is left of the game's files for video: the ceiling of this build (`limit`, game_free.flag.repo_chars; None: the one every account is held to), minus the
    reserve for the page and the server, minus every file the art already holds."""
    if limit is None:
        from .game_free.flag import repo_chars
        limit = repo_chars(False)
    held = sum(-(-len(data) * 4 // 3) + 120 for data, _mime in art.files.values())
    return limit - RESERVE_CHARS - held


_CUT_LOCK = threading.Lock()          # one clip is cut at a time: three loops decoded together held 978 MB; the waits for Google stay parallel. The threads of this process; video_cut_lock holds back the other builds of the server (E14 step 2)


CLIP_START_S = 120.0    # no new clip is bought with less video time left: a clip bought then would mostly not be back in time (an estimate; the ordinary simulated build takes some 74 s a clip)
COLLECT_S = 180.0       # a round with no video time left takes the clips already bought that are ready (one status read each, no waiting) and cuts them, for at most this long (an estimate)


def _journal_spent(studio):
    """What the build has spent on Google so far (pictures and video together), from the durable journal that holds the cap (game_video.budget_journal), or None when the studio has none."""
    try:
        return Decimal(str(studio.provider.journal.spent_usd()))
    except AttributeError:
        return None


def _paid_and_known(studio, role: str) -> bool:
    """The journal has the paid request of this clip and Google's id for it."""
    from .game_video import video_prefix
    row = studio.provider.journal.find(video_prefix(studio.build_id) + role)
    return bool(row is not None and row.provider_task_id)


def _has_paid(studio, role: str) -> bool:
    """A clip already bought is still collected: the rate limit only stops new purchases. False when the studio keeps no journal."""
    try:
        return _paid_and_known(studio, role)
    except AttributeError:
        return False


def draw_videos(studio, art, *, looks: dict, genre: str = 'action', backgrounds: list | None = None, seconds_character: int = 3, seconds_background: int = 8, parallel: int = 3,
                budget_s: float = 1800.0, shows_person=None, consent: str | None = None, held_chars: int = 0, progress=None, time_left=None, stop=None,
                chars_limit: int | None = None, before_asking=None, collect_only: float | None = None, clips: bool = False, motion_set: str | None = None) -> None:
    """Ask game_video.make_clip for every motion of every character that has a picture (hero: MOTIONS['hero'], enemy: ['enemy'], boss: ['boss']; every hero, also when there are two, and the
    cartoon of the customer's photo, g.hero(), as the role 'hero') and one live loop per stage picture (`backgrounds`: what moves in each, from the model, None = that stage has no loop), cut
    each MP4 (make_motion / make_live_background) and put the results on `art` (art.motions, art.live, art.files). A motion or a loop that is refused, whose request fails or that is not back
    within `budget_s` is REPORTED (art.report['motions_failed'] / ['live_failed']) with its reason and is NEVER replaced by a drawing or by code; what the character does then is the owner's
    decision (one place: `_after_refusal`). What came back in time is kept. The money is the provider's: the cap error stops every later clip. Without a video tool nothing is asked
    (art.report['video']['blocked']): a clip paid for and then unreadable is the worst case. `shows_person`: a callable (role, kind) -> bool for a picture that shows a real person
    (or was drawn from a photo of one), with `consent`; without a consent those clips are not asked at all and the report says so.
    TIME: `budget_s` is the video time of the WHOLE build, over all its rounds (art.video_seconds). `time_left`: a callable, the seconds the build can give this step now
    (BuildControl.room_for_optional_work). With less than CLIP_START_S of either, nothing new is bought: the clips already bought that are ready are collected.
    `stop`: BuildControl.checkpoint. It is asked before each new paid request and at every tick; when it raises, nothing more is bought, what came back is kept
    and reported, and its exception leaves this call. `before_asking`: called once when there is a clip to ask for, before art.english is read.
    `collect_only` (a time.monotonic() moment): nothing is bought and nothing else is asked; only clips that are paid for, with an id in the journal, are waited for, until that moment."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from . import video_cut_lock
    rep = art.report
    rep.setdefault('motions', []), rep.setdefault('motions_failed', []), rep.setdefault('live', []), rep.setdefault('live_failed', [])
    before = rep.get('video') or {}                  # an earlier round of this build: its clips count too
    trial = getattr(getattr(studio, 'provider', None), 'trial_motions', None)          # a trial provider (providers/venice_video): the hero's motions first, then the others', no stage loop
    if trial:
        seconds_character = studio.provider.clip_seconds
    rep['video'] = {'genre': genre, 'genre_basis': 'keyword guess from the request', 'seconds_character': seconds_character, 'seconds_background': seconds_background,
                    'quoted_usd': before.get('quoted_usd', '0'), 'clips': before.get('clips', 0)}
    if motion_set is not None and trial:          # the catalogue and the wider set apply only where the build's money is capped (venice_video): every other route buys what it did
        rep['video']['motion_set'] = motion_set          # game_motion_catalog: a person of this kind of game gets only its motions (game_moves.wanted)
    if before.get('build_spent_usd') is not None:
        rep['video']['build_spent_usd'] = before['build_spent_usd']          # what an earlier round charged stays on the report when this round has nothing to ask (review of #905, S2)
    if before.get('library_hits'):
        rep['video']['library_hits'] = list(before['library_hits'])
    if before.get('library_errors'):
        rep['video']['library_errors'] = list(before['library_errors'])
    try:
        exe = _ffmpeg()
        video_cut_lock.ready()
        rep['video']['ffmpeg'] = {'path': exe, 'version': _ffmpeg_version(exe)}
        logging.getLogger('omni.game_motion').info('game video: ffmpeg %s (%s)', rep['video']['ffmpeg']['version'], exe)
    except (VideoError, video_cut_lock.CutLockError) as exc:
        rep['video']['blocked'] = str(exc)
        logging.getLogger('omni.game_motion').error('game video: nothing is asked, %s', exc)
        return
    kinds = {r['role']: r['kind'] for r in rep.get('roles', []) if r.get('kind')}
    person = shows_person if callable(shows_person) else (lambda role, kind: bool(shows_person))
    sources = {role: art.files[path][0] for role, path in art.sprites.items()}
    if art.hero and 'hero' not in sources:                 # the cartoon of the customer's photo (g.hero()) is the hero: it gets its motions too, drawn as the role 'hero'
        from . import game_studio_art as GA
        try:
            hero = art.files[art.hero][0]
            sources['hero'] = GA.key_pose(hero, hero)
            kinds['hero'] = 'hero'
            base_person = person
            person = lambda role, kind: True if role == 'hero' else base_person(role, kind)          # noqa: E731 -- it was drawn from a photo of a real person
        except GA.ArtError as exc:
            rep['motions_failed'].append({'role': 'hero', 'motion': None, 'reason': f'the hero of the photo has no clean figure on green: {exc}', 'asked': False})
    jobs = []
    for role in sorted(sources, key=lambda r: (KIND_RANK.get(kinds.get(r), 9), r)):
        for motion in sorted(MV.wanted(rep, role, kinds.get(role), genre), key=lambda m: MOTION_RANK.get(m, 99)):
            jobs.append(('motion', role, kinds.get(role), motion))
    if any(MV.is_person(rep, role) for role in sources):          # with people in the game, rounds: everybody's standing, walk and run before anybody's kick (a stable sort keeps hero, enemy, boss)
        jobs.sort(key=lambda j: MV.rank(j[3]))
    planned = rep.get('motion_plan') or {}          # game_motion_plan: a boss's asked moves come early and every asked clip before any other
    early = MP.early_moves(planned)
    if early and not trial:
        jobs.sort(key=lambda j: MV.rank('run') if (j[1], j[3]) in early else MV.rank(j[3]))
    live = [('live', n, 'stage', moving) for n, moving in enumerate(backgrounds or []) if moving and n < len(art.stages)]
    needed: tuple = ()
    if 'button_motions' in rep:          # OMNI_GAME_BUTTONS (game_free/buttons.py): the motions the customer's buttons need, the hero's own moves among them
        needed = (*rep['button_motions'], *(MV.MOVE_PREFIX + m['name'] for m in (MV.record(rep, 'hero') or {}).get('moves', [])))
    rest = [j for j in jobs if MV.is_person(rep, j[1]) and MV.rank(j[3]) > MV.rank('strike-b') and not (j[1] == 'hero' and j[3] in needed)]          # a person has ten motions: the moving backgrounds come before the rest of them, after everything else
    jobs = [j for j in jobs if j not in rest] + live + rest
    fighters = R.GENRES[genre]['kinds'] if genre in R.GENRES else ()          # a fighter's standing is the first round of the fight, whoever plays them
    later = lambda j: j in last_loops or j[0] == 'motion' and j[2] not in fighters and not MV.is_person(rep, j[1]) and ((j[2], j[3]) in LATER or (j[2] not in MOTIONS and MV.is_alive(rep, j[1])))          # noqa: E731
    drawn_rows = {r['role']: r for r in rep.get('roles', [])}

    def from_photo(role) -> bool:
        """The photo's cartoon, or a picture drawn around it: nothing of it is kept or looked up. In a game with a photo a picture that is not marked
        as drawn without it (a version made before the mark) counts as drawn from it."""
        mark = drawn_rows.get(role, {}).get('from_photo')
        return mark is True or bool(art.hero) and (art.sprites.get(role) in (None, art.hero) or mark is not False)

    said_person = person
    person = lambda role, kind: said_person(role, kind) or (kind != 'stage' and from_photo(role))          # noqa: E731 -- the flag and the words: a cast drawn around the person shows the person

    if not (consent or '').strip():          # nobody agreed to clips of the person in the photo: none is asked, and none that was paid for is collected
        for role in sorted({j[1] for j in jobs if j[0] == 'motion' and person(j[1], j[2])}):
            rep['motions_failed'][:] = [x for x in rep['motions_failed'] if not (x.get('role') == role and x.get('motion') is None)]
            rep['motions_failed'].append({'role': role, 'motion': None, 'reason': NO_CLIPS_AGREED, 'asked': False})
        jobs = [j for j in jobs if not person(j[1] if j[0] == 'motion' else 'stage', j[2])]
    jobs = [j for j in jobs if ((j[1], j[3]) if j[0] == 'motion' else ('stage', j[1])) not in art.video_done]        # a motion or a loop of an earlier round is never asked again
    from .providers.google_video import PRICES
    side = getattr(studio, 'loops', None) if trial else None          # the provider of the moving backgrounds, when it is not the one of the characters; the same journal
    last_loops: set = set()
    if trial:
        who = 'hero' if 'hero' in sources else min(sources, key=lambda r: (KIND_RANK.get(kinds.get(r), 9), r), default=None)
        loops = [j for j in jobs if j[0] == 'live']
        if loops and side is None:
            rep['video']['backgrounds_not_asked'] = {'stages': [j[1] for j in loops], 'reason': ('the model of the characters\' clips takes no end frame, and no other provider of a moving background is configured: '
                                                                                               f'{getattr(studio, "loops_off", "") or "none"}')[:300]}
            loops = []
        if loops:          # a background is never asked with a picture of a person of the photo
            from . import game_studio_art as GA
            of_photo = {j for j in loops if person('stage', 'stage') or f'stage-{j[1] + 1}' in GA.drawn_from_photo(art)}
            for j in of_photo:
                rep['live_failed'][:] = [x for x in rep['live_failed'] if x.get('stage') != j[1]]
                rep['live_failed'].append({'stage': j[1], 'reason': 'its picture shows the person of the photo: no moving background is asked with such a picture', 'asked': False})
            loops = [j for j in loops if j not in of_photo]
        if motion_set not in (None, 'action') and genre not in R.GENRES and who is not None and MV.is_person(rep, who):          # the hero is not bought a motion his kind of game has no use for
            trial = tuple(m for m in trial if m in CAT.GENRES[motion_set]['states'] or m in needed)
        if who in planned:          # a planned hero is bought nothing outside his plan
            trial = tuple(m for m in trial if m in planned[who]['motions'])
        jobs = _trial_order([j for j in jobs if j[0] == 'motion'], who, kinds, trial, art.video_done, needed, early)
        if loops:
            jobs, last_loops = _with_loops(jobs, loops, who, trial, min(n for n, moving in enumerate(backgrounds) if moving and n < len(art.stages)))
        rep['video']['trial'] = {'provider': studio.provider.name, 'model': studio.provider.model, 'character': who, 'motions': list(trial),
                                 'max_clips': studio.provider.trial_limits[0], 'max_usd': str(studio.provider.trial_limits[1]),
                                 'end_frame': 'not sent: the model is not documented to take one',
                                 **({'backgrounds': {'provider': side.provider.name, 'model': side.provider.model, 'resolution': side.resolution, 'price_verified': PRICES[side.resolution].verified}} if side is not None else {})}
    jobs = MP.asked_first(jobs, planned)
    unread = {e['role'] for e in (rep.get('character_library') or {}).get('errors', []) if e.get('unread')}          # its kept picture could not be read: a new drawing's clips would be a second purchase
    if any(j[0] == 'motion' and j[1] in unread for j in jobs):
        jobs = [j for j in jobs if not (j[0] == 'motion' and j[1] in unread)]
        rep['video']['character_unread'] = {'roles': sorted(unread), 'reason': 'the character library could not be read: no motion is bought again for a character that may be kept'}
    library = getattr(studio, 'library', None)          # clips paid for by any earlier build (game_motion_library)
    found: dict = {}

    def look_of(role) -> str:
        return str(looks.get(role) or '')

    def own_words(role, kind, motion) -> str | None:
        """The words of this motion that are this character's (its move, a person's base motion), or None: the genre's."""
        mine = MV.describe(rep, role, motion, genre) or (ALIVE_DESCRIBE.get(motion) if MV.is_alive(rep, role) and kind not in MOTIONS else None)
        if trial and motion in trial:
            mine = mine or MV.DESCRIBE.get(motion)          # "run" and the two strikes, for a character nobody declared a person
        return mine

    def words_of(role, kind, motion) -> str:
        return motion_words(motion, genre, own_words(role, kind, motion))

    def studio_of(j):
        """Who makes this job's clip: with a trial, a moving background is made by its own provider and nothing else is; else the one studio makes all."""
        return side if side is not None and j[0] == 'live' else studio

    def elsewhere(role_name, studio=studio) -> str | None:
        """The provider that paid for this role of the build when it is not the one that would be asked now (`studio`), else None: its id means nothing here."""
        journal = getattr(getattr(studio, 'provider', None), 'journal', None)
        if not callable(getattr(journal, 'find', None)) or not getattr(studio.provider, 'name', None):          # a studio that keeps no rows
            return None
        from .game_video import video_prefix
        row = journal.find(video_prefix(studio.build_id) + role_name)
        return None if row is None or row.provider == studio.provider.name else row.provider

    def sizes_of(provider_name) -> tuple:
        """The sizes a clip of this provider can have been asked at."""
        from .providers.google_video import PRICES
        from .providers.venice_video import NAME as VENICE, RESOLUTION
        return (RESOLUTION,) if provider_name == VENICE else tuple(PRICES)

    def in_library(j):
        """The library's clip for a motion job, or None; read once. A clip this build's own journal holds is received the usual way."""
        if library is None or j[0] != 'motion' or from_photo(j[1]) or (R.is_paid(studio, _role_name(j[1], j[3])) and not elsewhere(_role_name(j[1], j[3]))):
            return None
        if (j[1], j[3]) not in found:
            asked = (sources[j[1]], j[1], look_of(j[1]), j[3])
            hit = library.find(*asked, studio.resolution, words_of(j[1], j[2], j[3]))
            turned = getattr(art, 'unmirrored', {}).get(j[1])          # facing.py mirrored this picture: a clip kept for it as it was is taken (make_motion turns it round), not bought again
            if hit is None and turned is not None:
                hit = library.find(turned, *asked[1:], studio.resolution, words_of(j[1], j[2], j[3]))
            other = elsewhere(_role_name(j[1], j[3]))
            if hit is None and other:          # this build paid for it at another provider, at that provider's size
                for size in sizes_of(other):
                    kept = library.find(*asked, size, words_of(j[1], j[2], j[3]))
                    if kept is not None and kept[0].get('provider') == other:
                        hit = kept
                        break
            found[j[1], j[3]] = hit
        return found[j[1], j[3]]

    def known(j) -> bool:
        try:
            return in_library(j) is not None
        except Exception:        # noqa: BLE001 -- said again, loudly, by the job itself: it buys nothing
            return False

    if collect_only is not None:
        jobs = [j for j in jobs if known(j) or _paid_and_known(studio, _role_name(j[1], j[3]) if j[0] == 'motion' else _role_name('stage', j[1], 'loop'))]
    if chars_limit is None:
        from .game_free.flag import repo_chars
        chars_limit = repo_chars(False)
    limit = chars_limit
    room = room_chars(art, limit) - held_chars - REPAIR_PICTURES * -(-MAX_SPRITE_CHARS_BYTES * 4 // 3)
    reasons = {}
    clip_room = lambda kept: (-(-CLIP_MAX_BYTES * 4 // 3) + 120) * sum(j[0] == 'motion' and not later(j) for j in kept) if clips else 0          # noqa: E731
    def paid(j):          # the journal of this build holds it: an earlier attempt bought it. Not known: not paid
        try:
            return known(j) or R.is_paid(studio, _role_name(j[1], j[3]) if j[0] == 'motion' else _role_name('stage', j[1], 'loop'))
        except Exception:        # noqa: BLE001
            return False
    size_of = lambda j: worst_case_chars(*((1, 0) if j[0] == 'motion' else (0, 1)))          # noqa: E731
    keyless = []          # a trial without its key: what is not paid is not asked, takes no money of the plan, and is said as what it is (never as a price that was not given)
    if trial and getattr(studio.provider, 'missing', ''):
        keyless = [j for j in jobs if j[0] == 'motion' and not paid(j)]
        jobs = [j for j in jobs if j not in keyless]
    if keyless:
        rep['video']['character_key_missing'] = True
        if not before.get('character_key_missing'):          # once in a build, not once a round
            logging.getLogger('omni.game_motion').error('game video: no character video: VENICE_API_KEY1 is missing')
        for j in keyless:
            rep['motions_failed'][:] = [x for x in rep['motions_failed'] if not (x.get('role') == j[1] and x.get('motion') == j[3])]
            rep['motions_failed'].append({'role': j[1], 'motion': j[3], 'reason': NO_VENICE_KEY, 'asked': False, OPEN: True})
    if genre == 'fight' and not trial:                         # whole rounds, one motion for every fighter in each: no fighter is ahead of another when the room or the money ends
        price = {'motion': R.clip_usd(studio, seconds_character), 'live': R.clip_usd(studio, seconds_background)}
        jobs, dropped, used = R.plan(jobs, room=room, chars=size_of, money=R.money_left(studio, REPAIR_PICTURES), usd=lambda j: price[j[0]], later=later, keep=clip_room, paid=paid)
        left_out, reasons = [j for j, _why in dropped], {j: why for j, why in dropped}
    else:
        have, held = [], 0
        for j in jobs:          # what is already bought is collected first, wherever it stands in the order: the rules of the room only stop purchases
            if held + size_of(j) <= room and paid(j):
                have.append(j)
                held += size_of(j)
        others = [j for j in jobs if j not in have]
        first, last = [j for j in others if not later(j)], [j for j in others if later(j)]
        jobs, left_out, used = _fit_in_room(first, room - held)        # bought in priority order while the worst case still fits: the hero first, then rivals, the boss, the backgrounds
        short = any(size_of(j) <= room for j in left_out)          # a clip of higher priority left out for room: nothing later is bought; one that could never fit keeps nothing from the others
        more, over, also = _fit_in_room([] if short else last, room - held - used - clip_room(have + jobs))
        jobs, left_out, used = have + jobs + more, left_out + over + (last if short else []), held + used + also
    if trial:          # the money buys in the order of the jobs: what it does not reach is said, each clip with why, and nothing of lower priority is bought in its place
        reasons = {j: 'no room left in the files of the game' for j in left_out}
        price = studio.provider.clip_price.usd_per_second * seconds_character
        loop_price = None if side is None else R.clip_usd(side, seconds_background)          # the other provider's own quote
        clips_left, usd_left = studio.provider.journal.video_left()
        buy = []
        for j in jobs:
            cost = price if j[0] == 'motion' else loop_price
            can = min(clips_left, int(usd_left // cost))          # by this job's own price: a loop that does not fit keeps nothing from the cheaper clips of the characters after it
            if paid(j):
                buy.append(j)
            elif can > 0:
                buy.append(j)
                clips_left, usd_left = clips_left - 1, usd_left - cost
            else:
                left_out.append(j)
                reasons[j] = (f'{VIDEO_CAP} ({studio.provider.trial_limits[1]} USD, {studio.provider.trial_limits[0]} clips of {price} USD)' if j[0] == 'motion' else
                              f'{VIDEO_CAP} ({studio.provider.trial_limits[1]} USD for all video: this background is quoted at {cost} USD)')
        jobs = buy
    rep['video'].update({'worst_case_chars': used, 'room_chars': room})
    if genre == 'fight':
        rep['video']['after_refusal'] = AFTER_REFUSAL
    if left_out:
        rep['video']['not_asked'] = [{'role': j[1], 'motion': j[3]} if j[0] == 'motion' else {'stage': j[1]} for j in left_out]
        rep['video']['not_asked_reason'] = (f'the repository has room for {room:,} more characters of {limit:,} (the page, the customer\'s pictures and the pictures still to come are counted): '
                                            f'{len(left_out)} clip(s) were not asked')
        if reasons:                                            # a fighting game: each clip with its own reason (the room or the money), and one line that names the first
            rep['video']['not_asked'] = [{**x, 'reason': reasons[j]} for x, j in zip(rep['video']['not_asked'], left_out)]
            rep['video']['not_asked_reason'] = f'{len(left_out)} clip(s) were not asked: {reasons[left_out[0]]}'
        logging.getLogger('omni.game_motion').warning('game video: %s', rep['video']['not_asked_reason'])
    if not jobs:
        if rep['video'].get('not_asked_reason'):
            rep['video']['blocked'] = rep['video']['not_asked_reason']
        elif not keyless:
            rep['video']['nothing_to_ask'] = True          # every clip of the plan is already made or refused: a round with nothing left to ask is not a warning to the customer (review of #905, S2)
        return
    if callable(before_asking) and collect_only is None:
        before_asking()
    english = art.english or 'a 2D game'
    capped = {'motion': None, 'live': None}          # why the money ran out: for character clips (the cheapest, so for everything) or for the loops alone
    lock = threading.Lock()
    floor = min(CLIP_START_S, budget_s / 10)
    allowed = budget_s - art.video_seconds
    if callable(time_left):
        allowed = min(allowed, time_left())
    collect = allowed < floor
    started = time.monotonic()
    until = started + (COLLECT_S if collect else allowed)
    if collect_only is not None:
        collect, until = False, collect_only          # the clips are waited for, and may_buy refuses every purchase
    halted: list = []
    over: list = []                 # this call has ended, however it ended: a cut that still waits for the server's lock gives up

    def stopped() -> bool:
        with lock:                      # one thread asks at a time, and after the first refusal no one asks again (the live log says "stopped" once)
            if not halted and callable(stop):
                try:
                    stop()
                except BaseException as exc:        # noqa: BLE001 -- re-raised below, on the calling thread
                    halted.append(exc)
            return bool(halted)

    def may_buy() -> str:
        if collect_only is not None:
            return 'only clips that are already paid for are collected: no new clip is bought'
        if stopped():
            return 'the build was stopped: no new clip is bought'
        if collect or until - time.monotonic() < floor:
            return f'the video time of this build is used up (under {floor:.0f} s are left): no new clip is bought'
        return ''

    if stopped():
        raise halted[0]

    def cutting():
        return video_cut_lock.cutting(until=until, stopped=lambda: bool(halted or over))

    def tick_of_a_clip():
        return 'the build was stopped' if stopped() else None

    limited: list = []          # set once the limit did not lift within RATE_BUDGET_S: no new clip is asked

    def wait_for_the_limit(seconds: float) -> bool:
        with lock:
            waited = art.video_rate_waited          # on the art, not on the report: a build continued later starts with the whole allowance
            if waited + seconds > RATE_BUDGET_S:
                limited.append(True)
                return False
            art.video_rate_waited = waited + seconds
        time.sleep(seconds)
        return True

    def ask(on, **kw):
        if trial and on is studio:          # the trial's model takes no end frame; a moving background of another provider keeps it: it is what makes the loop
            kw['last_frame'] = None
        collected = False          # asked again after a timeout or an unusable answer: what comes back was accepted before, it says nothing of the limit
        for attempt in range(RETRIES + 1):
            try:
                got = make_clip(on, may_buy=may_buy, wait=not collect, wait_seconds=max(0.0, until - time.monotonic()), tick=tick_of_a_clip, **kw)
                if not collected and not getattr(got, 'reused', False):          # a new clip went through: the limit lifted, and the waiting before it does not count against the bound
                    with lock:
                        art.video_rate_waited = 0.0
                        limited.clear()
                return got
            except ProviderError as exc:
                if exc.code in RETRY_CODES and attempt < RETRIES and not collect:
                    collected = True
                    continue
                if exc.code == 'rate_limited' and on is studio and attempt < RETRIES and not collect and until - time.monotonic() > floor + RATE_WAIT_S * (attempt + 1) and not stopped() and wait_for_the_limit(RATE_WAIT_S * (attempt + 1)):
                    continue
                raise

    def one(job):
        what, key, kind, extra = job
        clip = None
        try:
            held = in_library(job)
        except Exception as exc:        # noqa: BLE001 -- what may already be paid for is never bought again
            from .game_motion_library import Untrusted
            logging.getLogger('omni.game_motion').error('game video: the motion library could not be read: %s', exc)
            return job, 'skipped', f'the motion library could not be read ({str(exc) if isinstance(exc, Untrusted) else type(exc).__name__}): nothing was bought', None
        if held is not None:
            entry, data = held
            held = Clip(role=_role_name(key, extra), data=data, seconds=entry['seconds'], width=entry['width'], height=entry['height'], audio=entry['audio'], quoted_usd=Decimal('0'),
                        price_verified=True, price_source='motion library', request_id=entry['request_id'], sha256=entry['sha256'], reused=True, problems=(),
                        library={k: entry[k] for k in ('matched_by', 'provider', 'paid_usd', 'sha256', 'character_sha256')})
        if held is None:
            try:
                other = elsewhere(_role_name(key, extra) if what == 'motion' else _role_name('stage', key, 'loop'), studio_of(job))
            except Exception as exc:        # noqa: BLE001 -- not known whose it is: nothing is asked
                return job, 'skipped', f'the build journal could not be read ({type(exc).__name__}): nothing was asked', None
            if other:
                return job, 'skipped', (f'paid at {other} and not in the motion library: it is not asked of {studio_of(job).provider.name} and not bought again; '
                                        f'OMNI_MEDIA_PROVIDER_VIDEO={other} receives it'), None
        broke = capped['motion'] or (capped['live'] if what == 'live' else None)
        if broke and held is None:
            try:
                paid = R.is_paid(studio, _role_name(key, extra) if what == 'motion' else _role_name('stage', key, 'loop'))
            except Exception as exc:        # noqa: BLE001 -- not known to be paid: not asked, and it stays open
                return job, 'skipped', f'{broke}; the journal could not be read ({type(exc).__name__})', None
            if not paid:
                return job, 'skipped', broke, None
        if limited and held is None:
            try:
                bought = _has_paid(studio, _role_name(key, extra) if what == 'motion' else _role_name('stage', key, 'loop'))
            except Exception:        # noqa: BLE001 -- not known to be paid: not asked, and it stays open
                bought = False
            if not bought:
                return job, 'skipped', f'not asked: the rate limit did not lift within {RATE_BUDGET_S:.0f} s of waiting', None
        try:
            if what == 'motion':
                role, motion = key, extra
                first = _on_green(sources[role])
                p = person(role, kind)
                cartoon_only, (about, described) = _for_a_person(art.look, p, english, looks.get(role) or role)
                looping = motion in LOOPING
                mine = own_words(role, kind, motion)
                if mine:
                    _c, (mine,) = _for_a_person(art.look, p, mine)
                clip = held or ask(studio, role=_role_name(role, motion, *(('again',) if (role, motion) in again else ())), first_frame=(first, 'image/png'), last_frame=(first, 'image/png') if looping else None or ((first, 'image/png') if motion == 'get-up' else None), references=(),
                           description=motion_prompt(described, kind, motion, genre, about, cartoon_only=cartoon_only, keep=_keep_the_look(art.look, cartoon_only), what=mine), seconds=seconds_character, aspect_ratio=CHARACTER_RATIO,
                           shows_person=p, consent=consent if p else None)
                with _CUT_LOCK, cutting():
                    made = make_motion(clip.data, role=role, motion=motion, loop=looping, in_place=motion in IN_PLACE, base=sources[role], **({'clip': True} if clips else {}))
                if library is not None and held is None and not from_photo(role):          # kept once it passed the cut: a refused clip would be refused again for ever
                    try:
                        library.keep(sources[role], role, look_of(role), motion, studio.resolution, words_of(role, kind, motion), clip.data,
                                     {'provider': getattr(studio.provider, 'name', 'unknown'), 'paid_usd': str(clip.quoted_usd), 'request_id': clip.request_id,
                                      'seconds': clip.seconds, 'width': clip.width, 'height': clip.height, 'audio': clip.audio})
                    except Exception as exc:        # noqa: BLE001 -- the paid clip is in the game whatever happens here; the loss is on the report
                        logging.getLogger('omni.game_motion').error('game video: %s %s was not kept in the motion library: %s', role, motion, exc)
                        with lock:
                            rep['video'].setdefault('library_errors', []).append({'role': role, 'motion': motion, 'reason': type(exc).__name__})          # never a storage's message: the report is served with the game
                return job, 'ok', made, clip
            n = key
            still = _as_png(art.files[art.stages[n]][0])          # the art step keeps a stage as WebP; its real type must be named, and Google's video is only known to take PNG and JPEG
            p = person('stage', 'stage')
            cartoon_only, (about,) = _for_a_person(art.look, p, english)
            clip = ask(studio_of(job), role=_role_name('stage', n, 'loop'), first_frame=(still, 'image/png'), last_frame=(still, 'image/png'), references=(), description=background_prompt(extra, about, cartoon_only=cartoon_only, keep=_keep_the_look(art.look, cartoon_only)),
                       seconds=seconds_background, aspect_ratio='16:9', shows_person=p, consent=consent if p else None)
            with _CUT_LOCK, cutting():
                return job, 'ok', make_live_background(clip.data, stage=n), clip
        except ProviderError as exc:
            if exc.code == 'cap':
                with lock:
                    capped[what] = f'{exc.code}: {exc.reason}'
            return job, {'cap': 'cap', 'held': 'skipped', 'rate_limited': 'skipped', 'spend_disabled': 'skipped', 'no_price': 'skipped', 'unknown_outcome': 'timeout', 'timeout': 'timeout', 'stopped': 'timeout', 'unusable': 'timeout'}.get(exc.code, 'failed'), f'{exc.code}: {exc.reason}'[:300], clip
        except (video_cut_lock.CutLockBusy, video_cut_lock.CutLockError) as exc:
            return job, 'timeout', f'{exc}: the clip is paid for and stays in the build journal, where a later round or a continued build can collect it', None          # None: the round that cuts it counts its price
        except Exception as exc:                    # noqa: BLE001 -- recorded with its reason: nothing is drawn in its place
            if isinstance(exc, ArtifactIntegrityError) or type(exc).__module__.startswith(('botocore', 'boto3')):          # a storage's message names the bucket and the account
                logging.getLogger('omni.game_motion').error('game video: %s', exc)
                return job, 'failed', type(exc).__name__, clip
            return job, 'failed', f'{type(exc).__name__}: {str(exc)[:300]}', clip      # a clip that was paid for and refused still counts its price

    again = set()                            # (role, motion) of the refused strikes asked a second time (AFTER_REFUSAL = 'again')
    pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix='game-video')
    futures = {pool.submit(one, j): j for j in jobs}
    spent = {'total': Decimal(str(rep['video']['quoted_usd']))}

    absorbed = set()

    def carry_clip(key, extra, value) -> dict:
        """The clip of a motion beside its strip, when there is one and it fits what is left once every job still out has had its room. The reason it is not there is written on the report."""
        reason = value.clip_missing
        most = None if art.roster else getattr(getattr(studio, 'provider', None), 'clips_on_page', None)          # a roster holds two fighters at a time; every other game loads all its videos at once
        if value.clip is not None and most is not None and sum('clip' in m for by in art.motions.values() for m in by.values()) >= most:
            reason = f'a phone holds the videos of {most} motions: this one plays its picture strip'
        elif value.clip is not None:
            out = [j for j in jobs if j not in absorbed] + [j for j in left_out if not later(j)]          # what a repair round may still ask for keeps its room: strips come before clips
            free = room_chars(art, limit) - (held_chars + REPAIR_PICTURES * -(-MAX_SPRITE_CHARS_BYTES * 4 // 3)) - worst_case_chars(sum(j[0] == 'motion' for j in out), sum(j[0] == 'live' for j in out))
            need = -(-len(value.clip) * 4 // 3) + 120
            if need <= free:
                path = CLIP_PATH.format(role=key, motion=extra)
                art.files[path] = (value.clip, 'video/mp4')
                meta = {'path': path, 'box': list(value.clip_box), 's': value.clip_s}
                art.motions[key][extra]['clip'] = meta
                return {'clip': {**meta, 'bytes': len(value.clip)}}
            reason = f'no room left in the game for it: {need} characters needed, {max(0, free)} left'
        if reason:
            logging.getLogger('omni.game_motion').warning('game video: %s %s has no clip and plays its picture strip: %s', key, extra, reason)
            return {'clip_missing': reason}
        return {}

    def absorb(job, outcome, value, clip):
        what, key, kind, extra = job
        absorbed.add(job)
        if what == 'motion' and not getattr(clip, 'library', None) and (clip is not None or outcome == 'timeout' and not str(value).startswith(('unknown_outcome:', 'stopped:'))):
            accepted.append(job)
        label = {'role': key, 'motion': extra} if what == 'motion' else {'stage': key}
        bucket_fail = rep['motions_failed'] if what == 'motion' else rep['live_failed']
        if getattr(clip, 'library', None):
            rep['video'].setdefault('library_hits', []).append({**label, **clip.library})
        if clip is not None:
            spent['total'] += Decimal(str(clip.quoted_usd))          # a job comes back with its clip once (art.video_done): one that is `reused` was bought by a round that timed out and counted nothing
            rep['video']['clips'] += 1
        free = outcome == 'cap' or (outcome == 'failed' and clip is None and str(value).startswith('refused:'))          # nothing was sent or charged
        if outcome not in ('skipped', 'timeout') and not free:
            art.video_done.add((key, extra) if what == 'motion' else ('stage', key))
        bucket_fail[:] = [x for x in bucket_fail if not all(x.get(k) == v for k, v in label.items())]          # one entry per clip, this round's; one that came back is no longer a failure
        if outcome != 'ok':
            bucket_fail.append({**label, 'reason': value, 'asked': outcome != 'skipped' or value.startswith('rate_limited'), **({OPEN: True} if outcome in ('skipped', 'timeout') or free else {}), **({'problems': list(clip.problems)} if clip is not None and clip.problems else {})})
            if _after_refusal(art, what, key, extra, paid=clip is not None and outcome == 'failed') == 'again' and (key, extra) not in again:
                again.add((key, extra))
                f = pool.submit(one, job)
                futures[f], order[f] = job, len(order)
                pending.add(f)
            return
        made_by = (getattr(clip, 'library', None) or {}).get('provider') or getattr(getattr(studio_of(job), 'provider', None), 'name', 'unknown')
        facts = {'provider': made_by, 'quoted_usd': str(clip.quoted_usd), 'clip_id': clip.request_id, 'problems': list(clip.problems), 'clip_size': f'{clip.width}x{clip.height}', 'clip_seconds': round(clip.seconds, 2)}
        if what == 'motion':
            path = MOTION_PATH.format(role=key, motion=extra)
            art.files[path] = (value.strip, MOTION_MIME)
            art.motions.setdefault(key, {})[extra] = {'path': path, 'frames': value.frames, 'fw': value.fw, 'fh': value.fh, 'fps': value.fps, 'loop': value.loop, 'src_h': value.src_h, 'ax': value.ax, 'ref_h': value.ref_h, **({'pp': True} if value.pp else {}), **({'hit': value.hit} if value.hit is not None else {})}
            rep['motions'].append({**value.report, 'path': path, **facts, **(carry_clip(key, extra, value) if clips else {})})
        else:
            path = LIVE_PATH.format(n=key)
            art.files[path] = (value.mp4, 'video/mp4')
            art.live[key] = path
            rep['live'].append({**value.report, 'path': path, **facts})


    tick = progress if callable(progress) else (lambda: None)
    pending = set(futures)
    order = {f: i for i, f in enumerate(futures)}

    offered: list = []          # the one round of buy_what_is_owed
    accepted: list = []          # character clips the provider took in this step: not one from the library, not a refusal, not an unknown outcome

    def money_now():
        """(clips, USD) the video cap still allows; None when the journal cannot be read: nothing is then bought or re-said on a guess, and nothing is raised over the owner's Stop."""
        try:
            return studio.provider.journal.video_left()
        except Exception as exc:        # noqa: BLE001
            logging.getLogger('omni.game_motion').error('game video: what the video cap still allows could not be read (%s): no further clip is bought', type(exc).__name__)
            return None

    def buy_what_is_owed():
        """Money of the cap that the planned clips did not take (refused: nothing was charged) is offered ONCE to the clips left out for the cap, under the same cap, clip limit and time:
        when at least one character clip was accepted, to the characters' clips in their order and then to the backgrounds; when none was, to the backgrounds alone."""
        left = money_now()
        if left is None:
            return
        clips_left, usd_left = left
        owed = [j for j in left_out if reasons[j].startswith(VIDEO_CAP) and (accepted or j[0] == 'live')]
        for j in sorted(owed, key=lambda j: j[0] == 'live'):          # a stable sort: each kind keeps the plan's order
            cost = loop_price if j[0] == 'live' else price
            if clips_left < 1 or cost > usd_left or may_buy():
                continue
            clips_left, usd_left = clips_left - 1, usd_left - cost
            left_out.remove(j), reasons.pop(j), jobs.append(j)
            f = pool.submit(one, j)
            futures[f], order[f] = j, len(order)
            pending.add(f)

    def say_what_was_left():
        """The video cap is named only for what it really does not pay: the rows of `not_asked` against the journal as it is now."""
        left = money_now()
        clips_left, usd_left = left if left is not None else (0, Decimal('0'))          # not read: every reason stays as it was
        for j in left_out:
            cost = loop_price if j[0] == 'live' else price
            if reasons[j].startswith(VIDEO_CAP) and clips_left > 0 and cost <= usd_left:
                reasons[j] = NOT_REACHED
                clips_left, usd_left = clips_left - 1, usd_left - cost
        rep['video'].pop('not_asked', None), rep['video'].pop('not_asked_reason', None)
        if left_out:
            rep['video']['not_asked'] = [{**({'role': j[1], 'motion': j[3]} if j[0] == 'motion' else {'stage': j[1]}), 'reason': reasons[j]} for j in left_out]
            rep['video']['not_asked_reason'] = f'{len(left_out)} clip(s) were not asked: {reasons[left_out[0]]}'

    try:
        tick()
        while pending and not stopped() and time.monotonic() < until:
            got, pending = wait(pending, timeout=min(PROGRESS_EVERY_S, max(0.0, until - time.monotonic())), return_when=FIRST_COMPLETED)
            for f in sorted(got, key=order.__getitem__):          # in the order the clips were planned, whatever the order they came back in
                absorb(*f.result())          # each clip that came back is kept in the game at once: a stop or a retry later does not cut it again
            if trial and not pending and not offered:
                offered.append(True)
                buy_what_is_owed()
            tick()          # the build's progress window (900 s, queueing.OWNER_BUILD_PROGRESS_WINDOW_SECONDS) sees a step that is alive: at least every PROGRESS_EVERY_S, and with every clip that came back and was cut
        late = 'the build was stopped' if halted else f'not back within {until - started:.0f} s'
        if genre == 'fight':                                   # what is still in the queue is taken out of it: nothing was sent for it, and the report of the fighters says so
            for f in [f for f in sorted(pending, key=order.__getitem__) if f.cancel()]:
                pending.discard(f)
                absorb(futures[f], 'skipped', ('the build was stopped' if halted else f'the {until - started:.0f} s of the video step ended') + ' before it was asked: nothing was sent', None)
        for f in sorted(pending, key=order.__getitem__):
            if f.done():
                absorb(*f.result())
            else:
                absorb(futures[f], 'timeout', f'{late}: what the provider may still have charged is in the build journal', None)
    finally:
        over.append(True)
        pool.shutdown(wait=False, cancel_futures=True)
        if not collect:
            art.video_seconds += time.monotonic() - started
    if trial and rep['video'].get('not_asked'):
        say_what_was_left()
    rep['live'].sort(key=lambda x: x['stage'])          # by stage, whichever loop came back and was cut first: the same clips write the same report
    if art.motions:          # games plan 1א: every role's motions against its standing one, source and screen apart (information: nothing is refused by it)
        rep['consistency'] = consistency(art.motions, {path: data for path, (data, _mime) in art.files.items()})
    rep['video']['quoted_usd'] = str(spent['total'])
    spent = _journal_spent(studio)
    if spent is not None:
        rep['video']['build_spent_usd'] = str(spent)            # the journal's own sum (pictures and video): the report above is what this process saw, this is what was charged
    if halted:
        raise halted[0]


# What a fighter does when his strike came back and was refused by the check. ONE value; the owner is asked (2026-12-23), until he answers it is as before:
#   'stand'        his standing motion plays, the report says which strike is missing;
#   'other-strike' his other strike plays in its place (stand_ins);
#   'again'        the clip is asked once more, as a new clip that is paid again (0.26 USD).
AFTER_REFUSAL = 'stand'
VIDEO_CAP = 'the video cap of the build'          # a clip not asked for this reason never comes in this build (game_layers keeps no room for it)
AFTER_REFUSALS = ('stand', 'other-strike', 'again')


def stand_ins(motions: dict, rule: str) -> dict:
    """The motions of a fighting game's page: with 'other-strike', a strike a fighter misses is the first strike he has; else as they are. The files and the report are not changed."""
    if rule not in AFTER_REFUSALS:
        raise ValueError(f'AFTER_REFUSAL is one of {AFTER_REFUSALS}, not {rule!r}')
    if rule != 'other-strike':
        return motions
    out = {}
    for role, by in motions.items():
        has = [m for m in R.STRIKES if m in by]
        out[role] = {**by, **{m: dict(by[has[0]]) for m in R.STRIKES if has and m not in by}}
    return out


def _after_refusal(art, what, key, extra, *, paid: bool = False) -> str | None:
    """What happens after a motion or a loop was refused or failed. THE ONE PLACE: a refused strike of a fighting game follows AFTER_REFUSAL ('again' is returned to ask it once more; 'other-strike' is
    applied where the page is written, stand_ins); everything else keeps its standing picture and the report draw_videos already wrote (the owner has not decided it: 2026-12-22, asked through the
    orchestrator). `paid`: the clip came back and our check refused it."""
    import logging
    if AFTER_REFUSAL not in AFTER_REFUSALS:
        raise ValueError(f'AFTER_REFUSAL is one of {AFTER_REFUSALS}, not {AFTER_REFUSAL!r}')
    if AFTER_REFUSAL == 'again' and paid and what == 'motion' and extra in R.STRIKES and (art.report.get('video') or {}).get('genre') == 'fight':
        return 'again'
    logging.getLogger('omni.game_motion').warning('game video: %s %s %s was refused or failed and keeps its standing picture (reason in .omni/art.json)', what, key, extra)


# ---- what the build writes into the page and the repository ---------------------------------------------------------------------------------------------
def paths_of(art) -> dict:
    """The part of window.__art that carries the videos: {'motions': {role: {motion: {path, frames, fw, fh, fps, loop, src_h}}}, 'live': [path or None per stage]}."""
    live = [art.live.get(n) for n in range(max(art.live) + 1)] if art.live else []
    fighters = R.on_screen(art.report.get('roles'), R.pictured(art)) if (art.report.get('video') or {}).get('genre') == 'fight' else {}
    motions = {r: dict(by) for r, by in art.motions.items()}
    if fighters:
        motions = stand_ins(motions, art.report['video'].get('after_refusal', 'stand'))
    motions, moves = MV.aliased(motions, art.report), MV.move_names(art.report)
    planned = list(art.report.get('motion_plan') or {})          # physics.js: for these roles a missing video is a motion that does not exist
    return {'motions': motions, 'live': live, 'video_on': True, **({'moves': moves} if moves else {}), **({'planned': planned} if planned else {}), **fighters}


def file_entries(art) -> dict:
    """The keys .omni/art.json gets when the build asked for video (and only then): what was made, what failed and why, what it cost."""
    rep = art.report
    return {**{k: rep[k] for k in ('motion_plan', 'motion_report') if rep.get(k)}, 'motions': [{k: v for k, v in m.items() if k != 'clip_id'} | {'clip_id': m.get('clip_id')} for m in rep.get('motions', [])], 'motions_failed': list(rep.get('motions_failed', [])),
            **({'characters': rep['characters']} if rep.get('characters') else {}),
            'live': list(rep.get('live', [])), 'live_failed': list(rep.get('live_failed', [])), 'video': dict(rep.get('video') or {}) | ({'roster_choice': rep['roster_choice'] | {'most_in_a_game': R.ROSTER_MAX}} if rep.get('roster_choice') else {}) | ({'roster': R.summary(art)} if (rep.get('video') or {}).get('genre') == 'fight' else {})}


def paths_from_file(doc: dict, repository: dict) -> dict:
    """The art paths of a repository that was built with video (an edit rebuilds the page from the files it holds): read from .omni/art.json, and only files that are really there."""
    motions: dict = {}
    for m in doc.get('motions') or []:
        if not isinstance(m, dict) or not all(k in m for k in ('role', 'motion', 'path', 'frames', 'fw', 'fh', 'fps', 'src_h')):
            raise ValueError(f'.omni/art.json motions entries are {{role, motion, path, frames, fw, fh, fps, src_h}}, not {m!r}')
        if m['path'] not in repository:
            raise ValueError(f'.omni/art.json names the motion file {m["path"]!r} and the repository does not hold it')
        motions.setdefault(m['role'], {})[m['motion']] = {'path': m['path'], 'frames': m['frames'], 'fw': m['fw'], 'fh': m['fh'], 'fps': m['fps'], 'loop': m['motion'] in LOOPING, 'src_h': m['src_h'], **({k: m[k] for k in ('ax', 'ref_h') if k in m}), **({'pp': True} if m.get('pingpong') else {}), **({'hit': m['hit_frame']} if isinstance(m.get('hit_frame'), int) else {})}
        if isinstance(m.get('clip'), dict):
            if not all(k in m['clip'] for k in ('path', 'box', 's')) or m['clip']['path'] not in repository:
                raise ValueError(f'.omni/art.json names a motion clip the repository does not hold, or without path, box and s: {m["clip"]!r}')
            motions[m['role']][m['motion']]['clip'] = {k: m['clip'][k] for k in ('path', 'box', 's')}
    stages: dict = {}
    for x in doc.get('live') or []:
        if not isinstance(x, dict) or 'stage' not in x or 'path' not in x:
            raise ValueError(f'.omni/art.json live entries are {{stage, path}}, not {x!r}')
        if x['path'] not in repository:
            raise ValueError(f'.omni/art.json names the video {x["path"]!r} and the repository does not hold it')
        stages[x['stage']] = x['path']
    live = [stages.get(n) for n in range(max(stages) + 1)] if stages else []
    drawn = {m[1] for p in repository if (m := re.fullmatch(r'assets/148ai-sprite-(.+)\.png', p))} | ({'hero'} if any(p.startswith('assets/148ai-hero-1.') for p in repository) else set())
    fighters = R.on_screen(doc.get('roles'), drawn) if (doc.get('video') or {}).get('genre') == 'fight' else {}
    if fighters:
        motions = stand_ins(motions, doc['video'].get('after_refusal', 'stand'))
    motions, moves = MV.aliased(motions, doc), MV.move_names(doc)
    planned = list(doc.get('motion_plan') or {})
    return {'motions': motions, 'live': live, 'video_on': True, **({'moves': moves} if moves else {}), **({'planned': planned} if planned else {}), **fighters}


def restore(art, at: dict) -> None:
    """What a build that continues needs of the videos: every clip the version has, and which are settled (made, or refused for good) and never asked again.
    A clip that was only held (nothing was bought) or is still awaited (OPEN) is not settled: draw_videos asks for its role again, and the build journal
    hands back a clip that was paid for. `at`: builder.art_paths of the version; art.report and art.files are already read back."""
    # a clip by its own path only: the page of a fighting game may play another strike in the place of a refused one (stand_ins), and that one was never bought
    art.motions = {role: {m: x for m, x in by.items() if x['path'] == MOTION_PATH.format(role=role, motion=m)} for role, by in (at.get('motions') or {}).items()}
    art.live = {n: path for n, path in enumerate(at.get('live') or []) if path}
    closed = [x for x in art.report.get('motions_failed', []) if not x.get(OPEN) and x.get('motion')]
    art.video_done = {(r, m) for r, by in art.motions.items() for m in by} | {(x['role'], x['motion']) for x in closed}
    art.video_done |= {('stage', n) for n in art.live} | {('stage', x['stage']) for x in art.report.get('live_failed', []) if not x.get(OPEN)}


def asset_paths(art: dict) -> list:
    """Every file a page's art names for the videos (the repository carries them next to the pictures)."""
    motions = [m for by in (art.get('motions') or {}).values() for m in by.values()]
    return list(dict.fromkeys([m['path'] for m in motions] + [m['clip']['path'] for m in motions if m.get('clip')])) + [p for p in (art.get('live') or []) if p]


def parse_backgrounds(raw) -> list:
    """The model's `backgrounds`: one line per stage saying what moves in that stage's picture (a string), or null/'' for a stage with nothing that moves. At most 5, 200 characters each;
    anything else is ignored (no loop is asked for that stage): the model's text is a request to a painter, nothing the platform runs."""
    if not isinstance(raw, list):
        return []
    return [(x.strip()[:200] if isinstance(x, str) and x.strip() else None) for x in raw[:5]]


def model_note(motion_set: str | None = None) -> dict:
    """What the model is told when OMNI_GAME_VIDEO=owner. `motion_set` is given only on the capped video route (venice_video): without it the words are the ones every other build is told."""
    more = sets = plays = ''
    also = 'a hero also "win", a boss "special"'
    if motion_set is not None:
        more = ('; a hero, enemy or boss also a heavy strike ("special"), a guard ("block") and a celebration ("win"). In a ball game the moves are usually "pass", "shoot", "tackle" and the keeper\'s '
                '"dive". A move plays once and does not loop: there is no running dribble yet, do not declare one')
        also = 'a hero, enemy or boss also "special" (a heavy strike), "block" and "win"'
        sets = CAT.note(motion_set)
    return {'answer': ('Google also animates the game. Add "backgrounds" to your JSON: a list with one line per stage, in stage order, saying what MOVES in that stage\'s background picture '
                       '(a flag waving, a traffic light changing, people walking, steam rising, water, clouds) or null when nothing should. The camera never moves and the ground stays where it is.'),
            'characters': ('In EVERY sprite of a character add "human": true for a person or a human-like figure (two arms, two legs), false otherwise. A person gets these videos: idle, walk, run, punch, '
                           'kick, jump, crouch, hit, fall, get-up'
                           f'{more}'
                           '. Decide from the role the character has in the customer_request what else it must do and add "moves": [{"name": "dive", "what": '
                           f'"dives to the side with both hands to stop a ball"}}], at most {MV.MAX_MOVES} per character, only what the game really plays (name: one lowercase word, not one of the base names; '
                           f'what: {MV.WHAT_MIN} to {MV.WHAT_MAX} characters).{sets} Every video costs money: players who look the same (a team in one kit) are ONE sprite that you draw many times; another kit '
                           'or another look is another sprite. To a sprite that is not a person but moves its own body (an animal, a creature, a vehicle; not an object that only slides, falls or spins) add '
                           '"alive": true: it gets idle and walk videos. A move a later answer only renames keeps its video when you add "was": "<its old name>" to it.'),
            'use': ('Every character with a sprite plays its OWN video motions: draw it with g.drawSprite(c, g.poseRole(role, state, g.time), x, feetY, height, {face, id}, fallback). state of a person: '
                    f'"idle" | "walk" | "run" | "punch" | "kick" | "jump" | "crouch" | "hit" | "fall" | "get-up" | the names of its moves; {also}. Not a person: hero '
                    '"idle" | "walk" | "jump" | "strike-a" | "strike-b" | "hit" | "win"; enemy "idle" | "walk" | "attack" | "hit"; boss "idle" | "walk" | "attack" | "special" | "hit" | "fall"; npc "idle" | "walk"; a sprite marked "alive" "idle" | "walk". '
                    'Pass the state the GAME is in: "walk" or "run" WHENEVER the character moves over the ground (never move it in "idle"), and for every button the player presses the motion that '
                    'shows it. When one sprite is drawn for several players give each its own id in the options ({id: 3}). A motion with no video shows the standing picture. A character with motions '
                    'is drawn by its frames only: no sx, sy, rot or bob on it. g.motionInfo(role, state) says how long a motion is and, for a strike, when it lands ({seconds, hit, hitAt}: the '
                    'opponent reacts at hitAt seconds after the strike began); a second strike in a row starts again only when you pass {since: g.time} in the options of the drawSprite call.')}
