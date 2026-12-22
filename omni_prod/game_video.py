"""From a Google video to what the game plays (owner's order 2026-12-22: every character moves by Google's own animation, nothing is animated in code).

This module starts AFTER there is an MP4: the provider (omni_prod/video_provider.py, another branch) turns a first picture, an optional last picture, reference pictures and a
description into an MP4 and says what it cost; here an MP4 becomes
- a MOTION: N transparent frames in one strip (a PNG), the feet of every frame on one line and the body on one middle, one size, rejected whole with the reason when a frame is empty, cut
  at the edge of the picture, has no flat green ground, or when the frames do not move. A rejected motion is NEVER replaced by a drawing or by an animation made in code: the report says
  the role, the motion and the reason, and the character keeps its standing picture;
- a LIVE BACKGROUND: the MP4 as it is (audio taken off), a poster of its first frame, and a measure of how well its last frame meets its first (a loop with a jump is rejected).
OMNI_GAME_VIDEO=off (default) | on. An unknown value raises. Off: nothing here runs and the build is the one main makes.
ffmpeg decodes (it is on the worker image only when the image says so: a missing ffmpeg is a loud VideoError, not a silent skip).
Tests: tests/test_game_video.py (the MP4s are made by ffmpeg from PIL frames: no provider, no money)."""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from decimal import Decimal

VIDEO_MODES = ('off', 'on')


def video_mode(env=None) -> str:
    """OMNI_GAME_VIDEO: 'off' (default) or 'on'. Anything else raises: a typo must not read as off."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_VIDEO') or 'off').strip().lower()
    if raw not in VIDEO_MODES:
        raise ValueError(f'OMNI_GAME_VIDEO must be one of {list(VIDEO_MODES)}, not {raw!r}')
    return raw


class VideoError(RuntimeError):
    """The video could not be turned into what the game plays (the reason is in the message). The caller says so and shows the still picture; it never draws a substitute."""


@dataclass(frozen=True)
class VideoClip:
    """What the provider returns: the MP4, its length in seconds, what it cost (USD, the provider's own number) and its id (the idempotency key's result)."""
    mp4: bytes
    seconds: float
    price_usd: Decimal
    id: str


@dataclass(frozen=True)
class Motion:
    strip: bytes            # one PNG, `frames` frames side by side, each fw x fh, transparent
    frames: int
    fw: int
    fh: int
    fps: int
    loop: bool
    report: dict


@dataclass(frozen=True)
class LiveBackground:
    mp4: bytes
    poster: bytes           # PNG of the first frame: shown while the video loads, and in place of it when it cannot play
    seconds: float
    loop_diff: float        # mean absolute difference (0..1) between the last frame and the first
    report: dict


# ---- limits (estimates, not measured on a real Google video: tuned after the first one) ----------------------------------------------------------------
MOTION_FRAMES = 8                    # frames kept of a clip, evenly spread
MOTION_FPS = 10
FRAME_MAX_SIDE = 256                 # the tallest side of a frame in the strip (a phone draws a character at most this tall)
EDGE = 2                             # pixels: a figure within this of the frame's edge is a figure cut off
MIN_FIGURE = 0.02                    # a frame is empty when less than this share of it is the figure
FOOT_TOLERANCE = 0.06                # of the frame's height: how far the feet of the frames may be from one line before the alignment
MIN_MOVE = 0.01                      # the two frames that differ most must differ in this share of the box
STRIP_MAX_BYTES = 1_500_000
LOOP_MAX_DIFF = 0.03                 # last frame vs first: mean absolute difference (0..1) above this is a loop with a visible jump
BG_MAX_BYTES = 6_000_000
BG_MAX_SECONDS = 10.0
CLIP_MIN_SECONDS = 0.5
DECODE_TIMEOUT_S = 60
BASIS = 'estimate, not measured: tuned after the first real Google video'


def _ffmpeg() -> str:
    path = shutil.which('ffmpeg')
    if not path:
        raise VideoError('ffmpeg is required to read a video and is not installed here')
    return path


def _run(cmd: list[str]) -> None:
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=DECODE_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as exc:
        raise VideoError(f'ffmpeg did not finish within {DECODE_TIMEOUT_S} s') from exc
    if done.returncode != 0:
        raise VideoError(f'ffmpeg refused the video: {done.stderr.decode("utf-8", "replace").strip()[-300:] or "no message"}')


def probe_seconds(mp4: bytes) -> float:
    """The video's length from its own header (ffprobe), not from what the provider said."""
    probe = shutil.which('ffprobe')
    if not probe:
        raise VideoError('ffprobe is required to read a video and is not installed here')
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'in.mp4')
        with open(path, 'wb') as f:
            f.write(mp4)
        try:
            done = subprocess.run([probe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', path], capture_output=True, timeout=DECODE_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired as exc:
            raise VideoError('ffprobe did not finish') from exc
        try:
            return float(done.stdout.decode().strip())
        except ValueError as exc:
            raise VideoError(f'the video has no readable length: {done.stderr.decode("utf-8", "replace").strip()[-200:]}') from exc


def decode_frames(mp4: bytes, *, max_frames: int = 240) -> list[bytes]:
    """Every frame of the MP4 as an RGB PNG, in order (at most max_frames: a longer video is refused, not cut)."""
    if not mp4:
        raise VideoError('the video is empty')
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'in.mp4')
        with open(src, 'wb') as f:
            f.write(mp4)
        _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-vsync', '0', os.path.join(d, 'f%04d.png')])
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
    return Image.open(io.BytesIO(data)).convert('RGBA')


def _alpha_box(im):
    alpha = im.getchannel('A').point(lambda a: 255 if a > 40 else 0)
    return alpha, alpha.getbbox()


def make_motion(mp4: bytes, *, role: str, motion: str, frames: int = MOTION_FRAMES, fps: int = MOTION_FPS, loop: bool = True, in_place: bool = True) -> Motion:
    """The frames of one motion. Every frame is keyed from the green, its figure measured; ONE failing frame rejects the whole motion with the reason (VideoError), the build never draws
    a frame in code. The feet of every frame are put on one line, the body of an `in_place` motion (stand, walk, hit) on one middle, every frame has one size. Four copies of one
    picture are refused (a video that does not move)."""
    from PIL import Image, ImageChops
    label = f'{role} {motion}'
    picked = _pick(decode_frames(mp4), frames)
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
    base_y = sorted(b[3] for _, b, _ in keyed)[len(keyed) // 2] if not in_place else max(b[3] for _, b, _ in keyed)
    centres = []
    for im, box, alpha in keyed:
        low = alpha.crop((0, int(box[1] + (box[3] - box[1]) * 0.7), w, box[3]))      # the legs: the lowest 30% of the figure
        lb = low.getbbox()
        centres.append(((lb[0] + lb[2]) / 2) if lb else (box[0] + box[2]) / 2)
    mid = sorted(centres)[len(centres) // 2]
    placed = []
    for (im, box, alpha), c in zip(keyed, centres):
        dx = round(mid - c) if in_place else 0
        dy = round(base_y - box[3]) if in_place else 0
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
    k = min(1.0, FRAME_MAX_SIDE / max(crops[0].size))
    fw, fh = max(1, round(crops[0].width * k)), max(1, round(crops[0].height * k))
    strip = Image.new('RGBA', (fw * len(crops), fh), (0, 0, 0, 0))
    for i, c in enumerate(crops):
        strip.paste(c.resize((fw, fh), Image.LANCZOS) if k < 1 else c, (i * fw, 0))
    buf = io.BytesIO()
    strip.save(buf, format='PNG', optimize=True)
    data = buf.getvalue()
    if len(data) > STRIP_MAX_BYTES:
        raise VideoError(f'{label}: the strip is {len(data)} bytes, at most {STRIP_MAX_BYTES}')
    return Motion(strip=data, frames=len(crops), fw=fw, fh=fh, fps=fps, loop=loop,
                  report={'role': role, 'motion': motion, 'frames': len(crops), 'fw': fw, 'fh': fh, 'fps': fps, 'foot_spread': round(foot_spread, 4), 'most_different': round(most, 4), 'basis': BASIS})


def _mean_diff(a_png: bytes, b_png: bytes) -> float:
    from PIL import Image, ImageChops, ImageStat
    a, b = Image.open(io.BytesIO(a_png)).convert('RGB'), Image.open(io.BytesIO(b_png)).convert('RGB')
    if a.size != b.size:
        raise VideoError(f'the first frame is {a.size} and the last {b.size}')
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / (3 * 255)


def make_live_background(mp4: bytes, *, stage: int) -> LiveBackground:
    """A background that moves: the MP4 with no sound track, a poster, and the proof that it loops (the last frame meets the first: mean difference at most LOOP_MAX_DIFF). A video that is
    too long, too big or does not loop is refused (VideoError); the stage then keeps its drawn picture."""
    label = f'stage {stage + 1} background'
    if not mp4:
        raise VideoError(f'{label}: the video is empty')
    seconds = probe_seconds(mp4)
    if not 0 < seconds <= BG_MAX_SECONDS:
        raise VideoError(f'{label}: the video is {seconds:.1f} s, at most {BG_MAX_SECONDS:.0f} s')
    frames = decode_frames(mp4)
    if len(frames) < 2:
        raise VideoError(f'{label}: the video has {len(frames)} frame')
    diff = _mean_diff(frames[0], frames[-1])
    if diff > LOOP_MAX_DIFF:
        raise VideoError(f'{label}: the last frame does not meet the first (mean difference {diff:.1%}, at most {LOOP_MAX_DIFF:.0%}): the loop would jump ({BASIS})')
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, 'in.mp4'), os.path.join(d, 'out.mp4')
        with open(src, 'wb') as f:
            f.write(mp4)
        _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-c:v', 'copy', '-movflags', '+faststart', dst])      # no sound: a phone refuses autoplay with it
        with open(dst, 'rb') as f:
            clean = f.read()
    if len(clean) > BG_MAX_BYTES:
        raise VideoError(f'{label}: the video is {len(clean)} bytes, at most {BG_MAX_BYTES}')
    return LiveBackground(mp4=clean, poster=frames[0], seconds=seconds, loop_diff=diff,
                          report={'stage': stage, 'seconds': round(seconds, 2), 'loop_diff': round(diff, 4), 'bytes': len(clean), 'basis': BASIS})
