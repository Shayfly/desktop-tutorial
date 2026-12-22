"""From a Google video to what the game plays (owner's order 2026-12-22: every character moves by Google's own animation, nothing is animated in code).

This module starts AFTER there is an MP4: the provider (omni_prod/video_provider.py, another branch) turns a first picture, an optional last picture, reference pictures and a
description into an MP4 and says what it cost; here an MP4 becomes
- a MOTION: N transparent frames in one strip (a PNG), the feet of every frame on one line and the body on one middle, one size, rejected whole with the reason when a frame is empty, cut
  at the edge of the picture, has no flat green ground, or when the frames do not move. A rejected motion is NEVER replaced by a drawing or by an animation made in code: the report says
  the role, the motion and the reason, and the character keeps its standing picture;
- a LIVE BACKGROUND: the MP4 as it is (audio taken off), a poster of its first frame, and a measure of how well its last frame meets its first (a loop with a jump is rejected).
OMNI_GAME_VIDEO=off (default) | on. An unknown value raises. Off: nothing here runs and the build is the one main makes.
ffmpeg decodes (it is on the worker image only when the image says so: a missing ffmpeg is a loud VideoError, not a silent skip).
Tests: tests/test_game_motion.py (the MP4s are made by ffmpeg from PIL frames: no provider, no money)."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from decimal import Decimal

from .game_video import VideoError as ProviderError, make_clip      # the provider's function (PR #903): tests replace `make_clip` here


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
BG_MAX_BYTES = 2_000_000             # the platform's own limit for a carried MP4 (section_library.hero_video.MAX_BYTES)
BG_FPS = 24
BG_CRFS = (26, 30, 34, 38)           # tried in order until the file fits BG_MAX_BYTES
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
    return _strip_ground_line(Image.open(io.BytesIO(data)).convert('RGBA'))


GROUND_LINE_ROWS = 14                # a line drawn under the feet in the first picture is a few pixels thick; more than this is never taken for one
GROUND_LINE_WIDTH = 0.4              # of the picture's width: the opaque pixels of a row this wide are a line, a pair of feet is never that wide


def _strip_ground_line(im):
    """Google keeps a thin line under the feet when the first picture has one (the real clips: 4 rows across the picture, dark with a grey edge). From the lowest opaque row up, the rows whose
    opaque pixels span at least GROUND_LINE_WIDTH of the picture (at most GROUND_LINE_ROWS of them) are made transparent, and one row above them for the edge of the line's drawing; the feet
    above are untouched because a figure is never as wide as the picture."""
    w, h = im.size
    px = im.load()
    rows = []
    for y in range(h - 1, -1, -1):
        opaque = sum(1 for x in range(w) if px[x, y][3] > 8)        # the faint edge of the drawn line counts: the line's lowest row is mostly translucent
        if opaque == 0:
            if rows:
                break
            continue
        if opaque >= GROUND_LINE_WIDTH * w and len(rows) < GROUND_LINE_ROWS:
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
    src_h = union[3] - union[1]
    return Motion(strip=data, frames=len(crops), fw=fw, fh=fh, fps=fps, loop=loop, src_h=src_h,
                  report={'role': role, 'motion': motion, 'frames': len(crops), 'fw': fw, 'fh': fh, 'fps': fps, 'src_h': src_h, 'foot_spread': round(foot_spread, 4), 'most_different': round(most, 4), 'basis': BASIS})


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


def platform_mp4(mp4: bytes, *, seconds: float, label: str = 'video') -> bytes:
    """The MP4 in the layout the platform carries (section_library.hero_video: ONE layout, H.264 baseline/main, no B-frames, no sound, at most 2 MB, 10 s and 720p; a file in another layout is
    refused by repository_assets). ffmpeg re-encodes to an Annex B stream (main profile, one slice a frame, no B-frames, even frame times, at most 1280x720, the first crf that fits the size),
    its NAL units are cut apart here and written by hero_video.write; hero_video.check must then accept the file. VideoError with the reason otherwise."""
    from .section_library import hero_video as HV
    for crf in BG_CRFS:
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, 'in.mp4'), os.path.join(d, 'out.h264')
            with open(src, 'wb') as f:
                f.write(mp4)
            _run([_ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-vf', f'fps={BG_FPS},scale=w=min(1280\\,iw):h=min(720\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2',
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
        if len(data) <= BG_MAX_BYTES:
            try:
                HV.check(data)
            except HV.VideoRefused as exc:
                raise VideoError(f'{label}: the platform does not carry this video: {exc.reason}') from exc
            return data
    raise VideoError(f'{label}: the video does not fit {BG_MAX_BYTES} bytes even at the lowest quality tried (crf {BG_CRFS[-1]}); {seconds:.1f} s long')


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
    'enemy': ('walk', 'attack', 'hit'),
    'boss': ('walk', 'attack', 'special', 'hit', 'fall'),
}
LOOPING = frozenset({'idle', 'walk'})                 # the others play once and stop on their last frame
IN_PLACE = frozenset({'idle', 'walk', 'hit', 'win'})   # the body stays on one middle; a strike, a jump and a fall are allowed to travel in the frame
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


def genre_of(text: str) -> str:
    """'sport' when the game's request names a ball sport (so the strikes are a kick and a throw), else 'action'. A keyword guess, said so in the report: it is not read from the model."""
    t = (text or '').lower()
    return 'sport' if any(w in t for w in SPORT) else 'action'


def motion_prompt(look: str, kind: str, motion: str, genre: str, english: str) -> str:
    what = (SPORT_STRIKES if genre == 'sport' else STRIKES).get(motion) or DESCRIBE.get(motion) or motion
    return (f'A short animation for the 2D game "{english}". The first frame is the character of the game: {look}. Keep the SAME character in every frame: the same face, outfit, colours, proportions '
            f'and drawing style. The character {what}. A fixed camera, the whole character in the picture at one size, the feet on the same ground, on a flat pure green (0,255,0) background, '
            'no shadow on the ground and no line on the ground, no text, nothing in the green. ONLY this character is in the picture: no other person, no other body part, no blood, nothing enters '
            'from any edge. The whole character, hands and feet included, stays inside the picture with a wide empty green margin on both sides at every moment.')


def background_prompt(moving: str, english: str) -> str:
    return (f'A seamless loop for the 2D game "{english}": the first frame is the background of one stage and it is also the last frame. A fixed camera that does not move or zoom. Only this moves: '
            f'{moving}. The ground and the walking line stay exactly where they are in the picture. Nothing new enters the picture and nothing leaves it; at the end everything is back where it began.')


def _on_green(png: bytes, ratio=(9, 16)) -> bytes:
    """The first picture of a motion: the character's transparent sprite on the flat green the video is asked on, in the shape of the clip (portrait 9:16 for a character), as large as 62% of
    the width and 70% of the height with the feet at 88% of the height: a wide empty margin on every side (the real clips cut a punch at the edge of a picture the figure filled), and no
    ground line (Google keeps one that the first picture has)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGBA')
    box = im.getchannel('A').point(lambda a: 255 if a > 40 else 0).getbbox()
    if box:
        im = im.crop(box)
    h = 1280
    w = h * ratio[0] // ratio[1]
    k = min(0.62 * w / im.width, 0.70 * h / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    base = Image.new('RGBA', (w, h), (0, 255, 0, 255))
    base.alpha_composite(im, ((w - im.width) // 2, int(0.88 * h) - im.height))
    buf = io.BytesIO()
    base.convert('RGB').save(buf, format='PNG')
    return buf.getvalue()


MOTION_PATH = 'assets/148ai-motion-{role}-{motion}.png'
LIVE_PATH = 'assets/148ai-live-{n}.mp4'


def _role_name(*parts) -> str:
    """The provider's role (a build pays once per role): lowercase letters, digits and dashes, at most 64."""
    return re.sub(r'[^a-z0-9]+', '-', '-'.join(str(x).lower() for x in parts)).strip('-')[:64] or 'clip'


RETRY_CODES = ('timeout', 'unusable')            # the provider says: ask the same role again, nothing is paid twice
RETRIES = 2


def draw_videos(studio, art, *, looks: dict, genre: str = 'action', backgrounds: list | None = None, seconds_character: int = 3, seconds_background: int = 8, parallel: int = 3,
                budget_s: float = 1800.0, shows_person=None, consent: str | None = None) -> None:
    """Ask game_video.make_clip for every motion of every character that has a picture (hero: MOTIONS['hero'], enemy: ['enemy'], boss: ['boss']; every hero, also when there are two) and one
    live loop per stage picture (`backgrounds`: what moves in each, from the model, None = that stage has no loop), cut each MP4 (make_motion / make_live_background) and put the results on
    `art` (art.motions, art.live, art.files). A motion or a loop that is refused, or whose request fails, is REPORTED (art.report['motions_failed'] / ['live_failed']) with its reason and is
    NEVER replaced by a drawing or by code; what the character does then is the owner's decision (one place: `_after_refusal`). The money is the provider's: the cap error stops every later
    clip. `shows_person`: a callable (role, kind) -> bool for a picture that shows a real person (or was drawn from a photo of one), with `consent`."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    english = art.english or 'a 2D game'
    rep = art.report
    rep.setdefault('motions', []), rep.setdefault('motions_failed', []), rep.setdefault('live', []), rep.setdefault('live_failed', [])
    rep['video'] = {'genre': genre, 'genre_basis': 'keyword guess from the request', 'seconds_character': seconds_character, 'seconds_background': seconds_background, 'quoted_usd': '0', 'clips': 0}
    kinds = {r['role']: r['kind'] for r in rep.get('roles', []) if r.get('kind')}
    person = shows_person if callable(shows_person) else (lambda role, kind: bool(shows_person))
    jobs = []
    for role in sorted(art.sprites):
        kind = kinds.get(role)
        for motion in MOTIONS.get(kind or '', ()):
            jobs.append(('motion', role, kind, motion))
    for n, moving in enumerate(backgrounds or []):
        if moving and n < len(art.stages):
            jobs.append(('live', n, 'stage', moving))
    jobs = [j for j in jobs if ((j[1], j[3]) if j[0] == 'motion' else ('stage', j[1])) not in art.video_done]        # a motion or a loop of an earlier round is never asked again
    stop = {'cap': None}
    lock = threading.Lock()

    def ask(**kw):
        for attempt in range(RETRIES + 1):
            try:
                return make_clip(studio, **kw)
            except ProviderError as exc:
                if exc.code in RETRY_CODES and attempt < RETRIES:
                    continue
                raise

    def one(job):
        what, key, kind, extra = job
        clip = None
        if stop['cap']:
            return job, 'skipped', stop['cap'], None
        try:
            if what == 'motion':
                role, motion = key, extra
                sprite = art.files[art.sprites[role]][0]
                p = person(role, kind)
                clip = ask(role=_role_name(role, motion), first_frame=(_on_green(sprite), 'image/png'), last_frame=None, references=(), description=motion_prompt(looks.get(role) or role, kind, motion, genre, english),
                           seconds=seconds_character, aspect_ratio='9:16', shows_person=p, consent=consent if p else None)
                made = make_motion(clip.data, role=role, motion=motion, loop=motion in LOOPING, in_place=motion in IN_PLACE)
                return job, 'ok', made, clip
            n = key
            still = art.files[art.stages[n]][0]
            p = person('stage', 'stage')
            clip = ask(role=_role_name('stage', n, 'loop'), first_frame=(still, 'image/png'), last_frame=(still, 'image/png'), references=(), description=background_prompt(extra, english),
                       seconds=seconds_background, aspect_ratio='16:9', shows_person=p, consent=consent if p else None)
            return job, 'ok', make_live_background(clip.data, stage=n), clip
        except ProviderError as exc:
            if exc.code == 'cap':
                with lock:
                    stop['cap'] = f'{exc.code}: {exc.reason}'
            return job, 'cap' if exc.code == 'cap' else 'failed', f'{exc.code}: {exc.reason}'[:300], clip
        except Exception as exc:                    # noqa: BLE001 -- recorded with its reason: nothing is drawn in its place
            return job, 'failed', f'{type(exc).__name__}: {str(exc)[:300]}', clip      # a clip that was paid for and refused still counts its price

    pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix='game-video')
    try:
        results = list(pool.map(one, jobs, timeout=budget_s))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    total = Decimal('0')
    for (what, key, kind, extra), outcome, value, clip in results:
        label = {'role': key, 'motion': extra} if what == 'motion' else {'stage': key}
        bucket_fail = rep['motions_failed'] if what == 'motion' else rep['live_failed']
        if clip is not None:
            if not getattr(clip, 'reused', False):
                total += Decimal(str(clip.quoted_usd))
            rep['video']['clips'] += 1
        if outcome != 'skipped':
            art.video_done.add((key, extra) if what == 'motion' else ('stage', key))
        if outcome != 'ok':
            bucket_fail.append({**label, 'reason': value, 'asked': outcome != 'skipped', **({'problems': list(clip.problems)} if clip is not None and clip.problems else {})})
            _after_refusal(art, what, key, extra)
            continue
        facts = {'quoted_usd': str(clip.quoted_usd), 'clip_id': clip.request_id, 'problems': list(clip.problems), 'clip_size': f'{clip.width}x{clip.height}', 'clip_seconds': round(clip.seconds, 2)}
        if what == 'motion':
            path = MOTION_PATH.format(role=key, motion=extra)
            art.files[path] = (value.strip, 'image/png')
            art.motions.setdefault(key, {})[extra] = {'path': path, 'frames': value.frames, 'fw': value.fw, 'fh': value.fh, 'fps': value.fps, 'loop': value.loop, 'src_h': value.src_h}
            rep['motions'].append({**value.report, 'path': path, **facts})
        else:
            path = LIVE_PATH.format(n=key)
            art.files[path] = (value.mp4, 'video/mp4')
            art.live[key] = path
            rep['live'].append({**value.report, 'path': path, **facts})
    rep['video']['quoted_usd'] = str(total)


def _after_refusal(art, what, key, extra) -> None:
    """What happens after a motion or a loop was refused or failed. THE ONE PLACE: the owner has not decided it (2026-12-22, asked through the orchestrator), so nothing happens here but the
    report that draw_videos already wrote: the character keeps its standing picture and the stage its still one, and no default is chosen. Replace this body when the owner answers."""
    import logging
    logging.getLogger('omni.game_motion').warning('game video: %s %s %s was refused or failed and keeps its standing picture (reason in .omni/art.json)', what, key, extra)


# ---- what the build writes into the page and the repository ---------------------------------------------------------------------------------------------
def paths_of(art) -> dict:
    """The part of window.__art that carries the videos: {'motions': {role: {motion: {path, frames, fw, fh, fps, loop, src_h}}}, 'live': [path or None per stage]}."""
    live = [art.live.get(n) for n in range(max(art.live) + 1)] if art.live else []
    return {'motions': {r: dict(by) for r, by in art.motions.items()}, 'live': live}


def file_entries(art) -> dict:
    """The keys .omni/art.json gets when the build asked for video (and only then): what was made, what failed and why, what it cost."""
    rep = art.report
    return {'motions': [{k: v for k, v in m.items() if k != 'clip_id'} | {'clip_id': m.get('clip_id')} for m in rep.get('motions', [])], 'motions_failed': list(rep.get('motions_failed', [])),
            'live': list(rep.get('live', [])), 'live_failed': list(rep.get('live_failed', [])), 'video': dict(rep.get('video') or {})}


def paths_from_file(doc: dict, repository: dict) -> dict:
    """The art paths of a repository that was built with video (an edit rebuilds the page from the files it holds): read from .omni/art.json, and only files that are really there."""
    motions: dict = {}
    for m in doc.get('motions') or []:
        if not isinstance(m, dict) or not all(k in m for k in ('role', 'motion', 'path', 'frames', 'fw', 'fh', 'fps', 'src_h')):
            raise ValueError(f'.omni/art.json motions entries are {{role, motion, path, frames, fw, fh, fps, src_h}}, not {m!r}')
        if m['path'] not in repository:
            raise ValueError(f'.omni/art.json names the motion file {m["path"]!r} and the repository does not hold it')
        motions.setdefault(m['role'], {})[m['motion']] = {'path': m['path'], 'frames': m['frames'], 'fw': m['fw'], 'fh': m['fh'], 'fps': m['fps'], 'loop': m['motion'] in LOOPING, 'src_h': m['src_h']}
    stages: dict = {}
    for x in doc.get('live') or []:
        if not isinstance(x, dict) or 'stage' not in x or 'path' not in x:
            raise ValueError(f'.omni/art.json live entries are {{stage, path}}, not {x!r}')
        if x['path'] not in repository:
            raise ValueError(f'.omni/art.json names the video {x["path"]!r} and the repository does not hold it')
        stages[x['stage']] = x['path']
    live = [stages.get(n) for n in range(max(stages) + 1)] if stages else []
    return {'motions': motions, 'live': live}


def asset_paths(art: dict) -> list:
    """Every file a page's art names for the videos (the repository carries them next to the pictures)."""
    return [m['path'] for by in (art.get('motions') or {}).values() for m in by.values()] + [p for p in (art.get('live') or []) if p]


def parse_backgrounds(raw) -> list:
    """The model's `backgrounds`: one line per stage saying what moves in that stage's picture (a string), or null/'' for a stage with nothing that moves. At most 5, 200 characters each;
    anything else is ignored (no loop is asked for that stage): the model's text is a request to a painter, nothing the platform runs."""
    if not isinstance(raw, list):
        return []
    return [(x.strip()[:200] if isinstance(x, str) and x.strip() else None) for x in raw[:5]]


def model_note() -> dict:
    """What the model is told when OMNI_GAME_VIDEO=on."""
    return {'answer': ('Google also animates the game. Add "backgrounds" to your JSON: a list with one line per stage, in stage order, saying what MOVES in that stage\'s background picture '
                       '(a flag waving, a traffic light changing, people walking, steam rising, water, clouds) or null when nothing should. The camera never moves and the ground stays where it is.'),
            'use': ('Every character with a sprite plays its OWN video motions: draw it with g.drawSprite(c, g.poseRole(role, state, g.time), x, feetY, height, {face}, fallback). state: hero '
                    '"idle" | "walk" | "jump" | "strike-a" | "strike-b" | "hit" | "win"; enemy "walk" | "attack" | "hit"; boss "walk" | "attack" | "special" | "hit" | "fall". Pass the state the GAME is in; '
                    'a motion with no video shows the standing picture. A character with motions is drawn by its frames only: no sx, sy, rot or bob on it.')}
