"""A live video behind the hero of a site (warehouse 137 / 153, released by the owner on 2026-12-22: "כן ... ואת כל השדרוגים, כל המוזיקה למשחקים, רקע, וידאו לאתרים").

OMNI_SITE_VIDEO = off (default) | owner. An unknown value raises. `owner` is the owner's account only (pricing.owner_account, checked first) and
needs the hero picture site_art made (OMNI_SITE_ART=owner). Off, or any other account: nothing here runs, no provider is built and the site is the
site main builds (tests/test_site_video.py compares the pages byte for byte).

What happens on the owner's build, after site_art has made the hero picture and before the page is written:
  1. Google draws the clip FROM THAT PICTURE (game_video.make_clip, the one provider seam of PR #903): the first and the last frame are the hero
     picture itself, so the clip is the same scene made alive and a loop is asked for; no person with a face, no text, no logo, a still camera.
  2. The clip is decoded, its loop is MEASURED (the last frame against the first, compared with how far two neighbouring frames differ): a jump is
     closed by a short cross-fade into the first frame, and when even that does not close it the clip is not used (never judged by eye).
  3. ffmpeg re-encodes it with no sound into the one MP4 layout the platform carries (game_motion.platform_mp4 -> section_library.hero_video: at most
     2 MB, 10 s, 720p) and hero_video.check must accept it; for a site the file is fitted to SITE_CLIP_MAX_BYTES (500 KB) by quality and then by picture size.
  4. The file travels as assets/148ai-video-1.mp4 (site_art.SiteArtTransform); the content route puts it behind the headline with the hero picture
     as the poster (section_library.hero_video, `video_phones`: it plays on a phone as well; Save-Data and prefers-reduced-motion keep the picture,
     and a visible button pauses it).

What is promised:
- every failure (refused, timed out, unknown outcome, a loop that jumps, a file over the limit, ffmpeg missing, the cap) leaves the hero PICTURE and is
  said in `core.site_video` and in the build's evidence; it never stops a build and never pays twice (the clip's key is the build and the role, and a
  clip already paid for is read back, game_video.make_clip);
- the clip is counted inside the ONE cap of USD of the build's Google pictures (site_art.MAX_BUILD_USD), no new cap: it is not asked unless
  what the build already spent, plus the pictures still to come, plus its own price fits (`build_cap_allows`), and the durable journal checks the
  same sum again when the request is written (providers.image_provider.BuildBudgetJournal);
- nothing is sent without a price (the third-party price of providers/google_video.PRICES, UNVERIFIED), with the spend switches off, or after a call whose outcome is unknown.
The length and the ratios are one parameter, CLIP, in one place; tests do not depend on its values.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import logging
import os
import statistics
import tempfile
from decimal import Decimal

_LOG = logging.getLogger('omni.site_video')
_NO_LOCK = contextlib.nullcontext()

MODES = ('off', 'owner')
# THE one place for what a clip is. `ratios`: '16:9' (every screen), '9:16' (a phone held upright; asking for it costs a second clip, and
# the page plays the 9:16 file on a phone held upright, the 16:9 file everywhere else). The owner decides both numbers; the code and its tests read them from here.
CLIP = {'seconds': 8, 'ratios': ('16:9', '9:16'), 'resolution': '720p'}      # the owner, 2026-12-22 (through the coordinator): 8 s, 16:9 and 9:16, 720p
ROLE = 'site-hero-{ratio}'
PATH_INDEX = {'16:9': 1, '9:16': 2}                    # assets/148ai-video-<index>.mp4
LOOP_FACTOR = 3.0            # the last frame may differ from the first by this many times the usual step between two neighbouring frames
LOOP_FLOOR = 0.004           # ... and a difference this small (mean, 0..1) is never a jump
FADE_FRAMES = 12             # the cross-fade into the first frame lasts this many frames (half a second at 24 fps)
MAX_FRAMES = CLIP['seconds'] * 30 + 10        # a clip of CLIP seconds at 30 frames a second, and a few frames of margin (decode_frames refuses a longer one)
TOTAL_WAIT_SECONDS = 240      # the clips of one site may take this long TOGETHER (measured: 27 to 43 s a clip); a clip that is late is read back when the build runs again
MIN_WAIT_SECONDS = 20
SITE_CLIP_MAX_BYTES = 500_000   # one carried clip: two of them are 1.33 M characters of the repository's 8 M (the game's loops are 300,000; the platform's own limit is 2,000,000)
SITE_CRFS = (30, 34, 38, 42, 46, 51)
SHRINK_PERCENT = (75, 50)      # the picture gets smaller only when the lowest quality still does not fit
BUILD_RESERVE_SECONDS = 1800   # what the build keeps for writing and checking the site: the clips never wait into it (the owner's build ends at 90 minutes, queueing.OWNER_BUILD_CEILING_SECONDS)
NOT_SENT = ('input', 'no_price', 'spend_disabled', 'consent', 'cap', 'held')       # game_video.VideoError codes of a request that was never sent: nothing was charged
DESCRIPTION = ('The picture, brought to life: the same scene, the same composition and the same colours, with only slow natural movement in it '
               '(water, light, clouds, steam, smoke, leaves or fabric, whatever this scene has). The camera does not move, or drifts very slowly. '
               'No person with a visible face, no text, no lettering, no logo and no new object appears. The first and the last frame are this picture, '
               'so the movement runs in a smooth loop.')


class SiteVideoError(RuntimeError):
    """The clip could not be made or used. The hero picture stays; `reason` is said in the build's evidence. `code` is the video provider's own code when it ended it."""

    def __init__(self, message: str = '', code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


def site_video_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_SITE_VIDEO') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_SITE_VIDEO must be one of {list(MODES)}, not {raw!r}')
    return raw


def site_video_enabled(account_id, env=None) -> bool:
    """Only the owner's own account, hard-coded (pricing.owner_account, checked first), and only with OMNI_SITE_VIDEO=owner."""
    from .pricing import owner_account
    if not owner_account(account_id):
        return False
    return site_video_mode(env) == 'owner'


def estimate_usd(seconds: int | None = None, resolution: str | None = None, ratios=None) -> Decimal:
    """What the clips of one site are quoted at (the same sum providers.google_video.quote makes: seconds x price + the overhead), for the cap."""
    from .providers.google_video import OVERHEAD_USD, PRICES
    seconds, resolution = seconds or CLIP['seconds'], resolution or CLIP['resolution']
    price = PRICES.get(resolution)
    if price is None:
        raise SiteVideoError(f'the price of a {resolution} video is unknown')
    return (price.usd_per_second * seconds + OVERHEAD_USD) * len(ratios or CLIP['ratios'])


def journal_for(inner, *, build_id: str, env, planner_usd: Decimal):
    """The journal of one site build, holding the one cap of its Google pictures and its clips together: what the capability planner's own
    pictures cost (`planner_usd`) is taken off the cap, because the journal only knows the pictures site_art asked."""
    from . import site_art
    from .game_video import video_prefix
    from .providers.google_image import price, transparent_price
    from .providers.image_provider import BuildBudgetJournal
    known = [p for p in (price(env), transparent_price(env)) if p is not None]
    cap = site_art.MAX_BUILD_USD - Decimal(planner_usd)
    if cap <= 0:
        raise SiteVideoError('the planner pictures of this build already use the whole cap')
    return BuildBudgetJournal(inner, build_prefix=f'{build_id}:', picture_prefix=f'{build_id}:site-art:', picture_cap=site_art.MAX_SITE_IMAGES,
                              picture_usd=max(known) if known else site_art.MAX_IMAGE_USD, video_prefix=video_prefix(build_id), cap_usd=cap)


def _motion():
    """game_motion (PR #905): ffmpeg and the platform's one MP4 layout. Missing, or ffmpeg missing: a loud SiteVideoError, never a skip."""
    try:
        from . import game_motion as M
    except ImportError as exc:
        raise SiteVideoError(f'the video tools are not on this build ({exc})') from exc
    return M


def _wrap(call, *args, **kw):
    M = _motion()
    try:
        return call(M, *args, **kw)
    except M.VideoError as exc:
        raise SiteVideoError(str(exc)) from exc


def loop_numbers(frames: list) -> dict:
    """How far the last frame is from the first, and how far two neighbouring frames usually are (the median step), as mean differences 0..1."""
    M = _motion()
    steps = [M._mean_diff(frames[i], frames[i + 1]) for i in range(len(frames) - 1)]
    jump = M._mean_diff(frames[-1], frames[0])
    typical = statistics.median(steps)
    return {'jump': jump, 'typical_step': typical, 'limit': max(LOOP_FLOOR, LOOP_FACTOR * typical), 'max_step': max(steps)}


def _blend_to_first(frames: list, count: int) -> list:
    """The last `count` frames, each a step closer to the first frame; the last of them is the first frame itself."""
    from PIL import Image
    first = Image.open(io.BytesIO(frames[0])).convert('RGB')
    out = list(frames)
    n = min(count, len(frames) - 1)
    for k in range(n):
        index = len(frames) - n + k
        im = Image.open(io.BytesIO(frames[index])).convert('RGB')
        buf = io.BytesIO()
        Image.blend(im, first, (k + 1) / n).save(buf, 'PNG')
        out[index] = buf.getvalue()
    return out


def _encode(frames: list, *, fps: int) -> bytes:
    """An MP4 (H.264, no sound) of the PNG frames, for platform_mp4 to carry."""
    M = _motion()
    with tempfile.TemporaryDirectory() as d:
        for i, f in enumerate(frames):
            with open(os.path.join(d, f'f{i:04d}.png'), 'wb') as fh:
                fh.write(f)
        out = os.path.join(d, 'loop.mp4')
        try:
            M._run([M._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', str(fps), '-i', os.path.join(d, 'f%04d.png'),
                    '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', out])
        except M.VideoError as exc:
            raise SiteVideoError(str(exc)) from exc
        with open(out, 'rb') as fh:
            return fh.read()


def closed_loop(mp4: bytes, *, seconds: float) -> tuple[bytes, dict]:
    """(the MP4 whose last frame meets its first, what was measured). A jump is closed by a short cross-fade; a clip that still jumps raises."""
    M = _motion()
    try:
        frames = M.decode_frames(mp4, max_frames=MAX_FRAMES)
    except M.VideoError as exc:
        raise SiteVideoError(str(exc)) from exc
    if len(frames) < 4:
        raise SiteVideoError(f'the clip has {len(frames)} frames')
    before = loop_numbers(frames)
    note = {'frames': len(frames), 'jump': round(before['jump'], 5), 'typical_step': round(before['typical_step'], 5), 'limit': round(before['limit'], 5),
            'faded': False}
    if before['jump'] <= before['limit']:
        return mp4, note
    faded = _blend_to_first(frames, FADE_FRAMES)
    after = loop_numbers(faded)
    note.update(faded=True, jump_after_fade=round(after['jump'], 5), largest_step_after_fade=round(after['max_step'], 5))
    # The fade closes the loop by construction (the last frame IS the first), so what is judged is the fade itself: it is spread over FADE_FRAMES steps,
    # and a step bigger than what the clip's own movement allows is a flash the visitor would see. The limit is the ORIGINAL clip's, not the faded one's.
    if after['jump'] > before['limit'] or after['max_step'] > before['limit']:
        raise SiteVideoError(f'the loop jumps: the last frame differs from the first by {before["jump"]:.4f} (a neighbouring step is {before["typical_step"]:.4f}, '
                             f'at most {before["limit"]:.4f} is allowed), and a {FADE_FRAMES}-frame cross-fade still steps by {after["max_step"]:.4f}')
    return _encode(faded, fps=max(1, round(len(frames) / seconds))), note


def picture_for(hero: tuple, ratio: str) -> tuple:
    """The hero picture as the first and last frame of a clip of this ratio. 16:9 is the hero as it is. 9:16 is cut out of its middle, full height, by us, so that
    Google neither crops nor stretches it (the owner's phone shows the middle of the hero, as `object-fit: cover` does)."""
    if ratio == '16:9':
        return _motion()._as_png(hero[0]), 'image/png'      # a WebP rendition of the hero (web_rendition picks the smallest) goes to Google as a real PNG (#934: the one converter)
    if ratio != '9:16':
        raise SiteVideoError(f'a clip is 16:9 or 9:16, not {ratio!r}')
    from PIL import Image
    im = Image.open(io.BytesIO(hero[0])).convert('RGB')
    width = max(2, int(im.height * 9 / 16) // 2 * 2)
    if width >= im.width:
        raise SiteVideoError(f'the hero picture {im.width}x{im.height} is not wider than a 9:16 picture of its height')
    left = (im.width - width) // 2
    out = io.BytesIO()
    im.crop((left, 0, left + width, im.height)).save(out, 'PNG')
    return out.getvalue(), 'image/png'


def make_clip_file(studio, hero: tuple, *, ratio: str = '16:9', seconds: int | None = None, resolution: str | None = None, make=None,
                   wait_seconds=None, tick=None) -> dict:
    """One clip of the hero picture as the platform's MP4. `hero` is (bytes, mime). Returns {'mp4', 'path', 'content', 'report'}; raises SiteVideoError."""
    from . import game_video as GV
    from .section_library import hero_video as HV
    seconds, resolution = int(seconds or CLIP['seconds']), resolution or CLIP['resolution']
    role = ROLE.format(ratio=ratio.replace(':', 'x'))
    try:
        frame = picture_for(hero, ratio)
        clip = (make or GV.make_clip)(studio, role=role, first_frame=frame, last_frame=frame, description=DESCRIPTION, seconds=seconds, resolution=resolution,
                                      aspect_ratio=ratio, shows_person=False, wait_seconds=wait_seconds, tick=tick)
    except GV.VideoError as exc:
        raise SiteVideoError(f'Google: {exc.code}: {exc.reason}', code=exc.code) from exc
    if (clip.width > clip.height) != (ratio == '16:9'):          # the file came back the wrong way up: it is not the clip that was asked for, and it is not used
        raise SiteVideoError(f'a {ratio} clip was asked and the file Google returned is {clip.width}x{clip.height}: the clip is rejected', code='wrong_shape')
    looped, loop = closed_loop(clip.data, seconds=clip.seconds)
    M = _motion()
    mp4, shrunk = fit_file(M, looped, seconds=clip.seconds)
    carried, content = HV.carry(mp4, PATH_INDEX[ratio])
    report = {'role': role, 'ratio': ratio, 'seconds': round(clip.seconds, 2), 'bytes': len(mp4), 'sha256': hashlib.sha256(mp4).hexdigest(),
              'quoted_usd': str(clip.quoted_usd), 'price_verified': clip.price_verified, 'reused': clip.reused, 'request_id': clip.request_id,
              'asked_against_measured': list(clip.problems), 'loop': loop, 'scaled_to_percent': shrunk, 'audio_in_clip': clip.audio, 'basis': 'estimate: third-party price, not read at Google'}
    return {'mp4': mp4, 'path': carried.path, 'content': content, 'report': report}


def _shrink(M, mp4: bytes, percent: int) -> bytes:
    """The same clip at `percent` of its width and height (even sizes), lightly compressed, for platform_mp4 to carry. ffmpeg is the one the game video step uses."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, 'in.mp4'), os.path.join(d, 'out.mp4')
        with open(src, 'wb') as f:
            f.write(mp4)
        M._run([M._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-an', '-vf', f'scale=trunc(iw*{percent}/200)*2:trunc(ih*{percent}/200)*2',
                '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p', '-threads', '1', dst])
        with open(dst, 'rb') as f:
            return f.read()


def fit_file(M, looped: bytes, *, seconds: float) -> tuple:
    """(file, percent): the clip in the platform's layout within SITE_CLIP_MAX_BYTES. The paid clip is never thrown away for its size: the quality goes down first
    (SITE_CRFS), then the picture gets smaller (SHRINK_PERCENT, in order); SiteVideoError only when every step failed."""
    last = None
    for percent in (100, *SHRINK_PERCENT):
        try:
            source = looped if percent == 100 else _shrink(M, looped, percent)
            return M.platform_mp4(source, seconds=seconds, label='site video', max_bytes=SITE_CLIP_MAX_BYTES, crfs=SITE_CRFS), percent
        except M.VideoError as exc:
            last = exc
    raise SiteVideoError(f'{last} (tried at 100% and {list(SHRINK_PERCENT)}% of the size)') from last


def paid_usd(studio, build_id: str, ratio: str):
    """What an earlier attempt of this build paid (or was quoted) for this ratio's clip, or None when it has none: the journal's row for the clip's key.
    The same key make_clip reads back, so a re-queued build gets its clips again and never buys them twice."""
    from . import game_video as GV
    provider = getattr(studio, 'provider', None)
    if provider is None or not callable(getattr(provider, 'stored', None)):
        return None
    key = GV.video_prefix(build_id) + ROLE.format(ratio=ratio.replace(':', 'x'))
    if provider.stored(key) is None:
        return None
    kept = provider.journal.priced_at(key)
    return Decimal(kept) if kept is not None else estimate_usd(ratios=[ratio])     # a row with no price: counted at what a clip is quoted at (never below what was spent)


def route_shows_video(core) -> bool:
    """The content route (site_content, the section library) is the only one that puts a clip behind the hero (render.py): on the legacy route a clip would be
    paid for and carried as a file that no page shows. `core.site_route` is set when the route is decided, before site_art runs."""
    from .site_content import ROUTE
    return getattr(getattr(core, 'site_route', None), 'route', None) == ROUTE


def _ticker(core):
    """What make_clip calls before every status request of a clip: the build is alive (control.progress), and a stop of the build (cancelled by its owner, out
    of time, no progress) ends the wait. The paid clip is read back when the build runs again."""
    progress, checkpoint = getattr(core, 'build_progress', None), getattr(core, 'build_checkpoint', None)

    def tick():
        if progress is not None:
            try:
                progress()
            except Exception:  # noqa: BLE001 -- a heartbeat that fails is logged by the control itself; a stale worker is a BaseException and passes
                _LOG.warning('SITE_VIDEO progress report failed', exc_info=True)
        if checkpoint is not None:
            try:
                checkpoint()
            except Exception as exc:  # noqa: BLE001 -- BuildCancelled, BuildDeadline: stop waiting; the build stops at its own next step
                return f'the build was stopped while the clip was made ({type(exc).__name__})'
        return None
    return tick


NO_ROOM_NOTE = {'he': 'לא הוספנו וידאו ברקע, כי האתר כבר מלא בתמונות ואין בו מקום לקובץ וידאו. האתר והתמונות לא נפגעו.',
                'en': 'We did not add a background video, because the site is already full of pictures and has no room for a video file. The site and its pictures are untouched.'}
ENVELOPE_CHARS = 120                      # the head of a carried file (repository_assets: `148ai-binary:v1;mime=...;sha256=...;base64,`)
SITE_TEXT_RESERVE_CHARS = 1_000_000       # the page, its styles and scripts: 174,894 characters measured on the production row of the content route, kept at five times that


def carried_chars(n_bytes: int) -> int:
    """The characters a file of `n_bytes` takes in the repository (base64 and the head)."""
    return -(-int(n_bytes) * 4 // 3) + ENVELOPE_CHARS


def item_picture_bytes(hero_bytes, hero_side=None) -> int:
    """What one item or gallery picture of this site weighs: the measured hero scaled by the pixels of its place (web_rendition.PLACE_SIDE: the hero 1600 px, an item 1024 px,
    so about 0.41 of its pixels), never above MAX_IMAGE_BYTES, the bound every picture is held to. An estimate (the pictures are not made yet), said so in the report."""
    from .web_rendition import PLACE_SIDE
    site_art = site_art_module()
    side = max(1, int(hero_side or PLACE_SIDE['hero']))
    scale = min(1.0, PLACE_SIDE['products'] / side) ** 2
    return min(site_art.MAX_IMAGE_BYTES, -(-int(len(hero_bytes) * scale) // 1))


def room_needed(hero_bytes, n_clips: int, *, hero_side=None, made: int = 1) -> int:
    """The worst case of the whole site, in characters of the repository: the page; the `made` pictures this build already holds (the hero, the share scene, the story, the
    planner's), each counted at the hero's size; the pictures still to come (MAX_SITE_IMAGES minus `made`), each at the size of an item picture (item_picture_bytes);
    and `n_clips` clips at SITE_CLIP_MAX_BYTES. An estimate, said so in the report."""
    site_art = site_art_module()
    hero = min(len(hero_bytes), site_art.MAX_IMAGE_BYTES)
    made = max(1, min(int(made), site_art.MAX_SITE_IMAGES))
    return (SITE_TEXT_RESERVE_CHARS + made * carried_chars(hero)
            + (site_art.MAX_SITE_IMAGES - made) * carried_chars(item_picture_bytes(hero_bytes, hero_side))
            + n_clips * carried_chars(SITE_CLIP_MAX_BYTES))


def _repo_limit(env=None) -> int:
    """The characters one site's files may total: the number repository_patch.apply_patch holds every patch to (a site over it dies after the money is spent). Read from that
    function's own default, so there is one number. The game's own ceiling (OMNI_GAME_REPO_CHARS) is for games and does not apply to a site."""
    import inspect
    from . import repository_patch
    return int(inspect.signature(repository_patch.apply_patch).parameters['max_total_chars'].default)


def room_fits(hero_bytes, n_clips: int, env, **kw) -> bool:
    return room_needed(hero_bytes, n_clips, **kw) <= _repo_limit(env)


def room_text(hero_bytes, n_clips: int, env, **kw) -> str:
    return f'{room_needed(hero_bytes, n_clips, **kw):,} characters needed (estimate) of {_repo_limit(env):,}'


def commercial_use(env=None) -> str:
    """'declared' or 'not declared': what the operator declared in OMNI_GOOGLE_VIDEO_COMMERCIAL_USE about selling Google's video. It is a record for the build's evidence and blocks
    nothing: the owner approved the video for his own account knowing that the terms were not read (coordinator's review of #911, B1; nothing on the request path reads the variable)."""
    env = os.environ if env is None else env
    return 'declared' if str(env.get('OMNI_GOOGLE_VIDEO_COMMERCIAL_USE', '')).strip().lower() == 'true' else 'not declared'


def _stopped(core):
    """A reason (string) when the build has been stopped or is out of time (the owner pressed stop, the ceiling, no progress), else None. Asked before
    every NEW purchase: a stopped build buys nothing more (a clip already paid for is still read back, for it costs nothing)."""
    check = getattr(core, 'build_checkpoint', None)
    if check is None:
        return None
    try:
        check()
    except Exception as exc:  # noqa: BLE001 -- BuildCancelled, BuildDeadline, GateEscalation: the build is over or ending
        return f'the build was stopped ({type(exc).__name__})'
    return None


def _build_wait(core) -> float:
    """How long the clips may wait together: TOTAL_WAIT_SECONDS, less than that when the build has little time left (it keeps BUILD_RESERVE_SECONDS)."""
    left = getattr(core, 'time_left', None)
    if not callable(left):
        return float(TOTAL_WAIT_SECONDS)
    return max(0.0, min(float(TOTAL_WAIT_SECONDS), float(left()) - BUILD_RESERVE_SECONDS))


def _count(spend: dict, usd: Decimal) -> None:
    with getattr(site_art_module(), 'SPEND_LOCK', _NO_LOCK):          # the one lock of the build's picture counts (site_art, PR #910); main has none: nothing else runs here yet
        spend['quoted'] = Decimal(spend['quoted']) + usd


def site_art_module():
    from . import site_art
    return site_art


def install(core, *, hero, spend: dict, stop=None, studio_factory, build_id: str, planner_usd, env=None, make=None, clock=None, no_clip: str | None = None) -> dict:
    """The worker's step after site_art made the hero: asks for the clips CLIP names, one after the other, and records the outcome in `core.site_video`.
    Returns the files to carry ({path: (bytes, 'video/mp4')}). Never raises: a clip that could not be made leaves the picture and says why.
    `no_clip` is a reason that no NEW clip may be bought for this build (the nightly self-test): nothing is opened or asked. A build that is only being delivered
    (core.only_delivering) buys none either, but reads back what an earlier attempt paid.
    Before the FIRST request everything a clip needs is checked (the hero, the planner's spend, no stop of the picture step, a page route that shows a video,
    ffmpeg, the cap); the 9:16 clip is asked only after the 16:9 one came back usable. Each clip is counted in `spend['quoted']` BEFORE it is asked."""
    site_art = site_art_module()
    import time
    clock = clock or time.monotonic
    report = {'mode': 'owner', 'clips': [], 'failed': [], 'estimate_usd': str(estimate_usd()), 'wait_seconds': TOTAL_WAIT_SECONDS,
              'commercial_use': commercial_use(env)}
    core.site_video = report
    files: dict = {}

    def refuse(reason: str) -> dict:
        report['failed'].append({'reason': reason})
        _LOG.warning('SITE_VIDEO_FALLBACK build=%s %s', build_id, reason)
        return files
    if hero is None:
        return refuse('the site has no generated hero picture to bring to life')
    if planner_usd is None:
        return refuse('what the capability planner already spent on this build could not be read: no clip is asked')
    if spend is None:
        return refuse('no clip is asked: the picture step did not finish')
    if stop:
        return refuse(f'no clip is asked: {stop}')
    if no_clip:
        return refuse(f'no clip is asked: {no_clip}')
    if why := _stopped(core):
        return refuse(f'no clip is asked: {why}')
    if not route_shows_video(core):
        return refuse('no clip is asked: this build\'s page route does not put a video behind the hero (it would be paid for and never shown)')
    try:
        _motion()._ffmpeg()
    except Exception as exc:  # noqa: BLE001 -- the tools that make the clip usable are not on this machine: nothing is paid for
        return refuse(f'no clip is asked: ffmpeg is not available ({type(exc).__name__}: {str(exc)[:160]})')
    try:
        earlier, quoted = Decimal(spend['earlier']), Decimal(spend['quoted'])
        # The pictures this build may still ask (the item pictures come later, after this step) stay inside the cap too, at the price quoted for a picture: every
        # picture slot not yet used is kept. The clips are bought NOW, before them, so the hero's clip is never left without budget. When both ratios do not fit,
        # the 16:9 clip alone is tried; when not even that fits, no clip is asked.
        slots = max(len(site_art.ITEM_ROLES), int(getattr(site_art, 'MAX_SITE_IMAGES', 0)) - int(spend.get('calls') or 0))
        reserve = (spend.get('price') or site_art.MAX_IMAGE_USD) * slots
        studio = studio_factory(Decimal(planner_usd))
        # A clip an earlier attempt of this build already paid for is read back and costs nothing now, whatever the cap says (`earlier` holds the
        # pictures only: the clips' own prices are in the journal's rows, so they are counted here, once, as quoted when they were paid).
        # A request of an earlier attempt that left no id (the worker died while it was sent) may have been charged: that ratio is never asked again, it
        # stays counted at the quote, and it does not take the other ratio's paid clip with it.
        from .providers.image_provider import AmbiguousSubmission
        paid, unsure = {}, []
        for r in CLIP['ratios']:
            try:
                if (p := paid_usd(studio, build_id, r)) is not None:
                    paid[r] = p
            except AmbiguousSubmission as exc:
                unsure.append(r)
                report['failed'].append({'ratio': r, 'reason': f'{type(exc).__name__}: {str(exc)[:300]}', 'code': 'unknown_outcome'})
        unsure_usd = estimate_usd(ratios=unsure) if unsure else Decimal('0')
        ratios = [r for r in CLIP['ratios'] if r not in paid and r not in unsure]
        if getattr(core, 'only_delivering', None) is True:
            ratios = []                     # the build has finished and is only being delivered: nothing new is bought
        while ratios and not site_art.build_cap_allows(earlier + reserve, quoted + unsure_usd + sum(paid.values(), Decimal('0')), estimate_usd(ratios=ratios)):
            ratios.pop()
        if not ratios and not paid and getattr(core, 'only_delivering', None) is True:
            return refuse('no clip is asked: the build had finished and is only being delivered')
        room_kw = {'hero_side': max(int(hero[2]), int(hero[3])), 'made': site_art.used_images(spend)}
        while ratios and not room_fits(hero[0], len(ratios) + len(paid), env, **room_kw):          # the repository's room: a site over it dies after the money is spent
            ratios.pop()
            report['failed'].append({'reason': f'the repository has no room for {len(ratios) + len(paid) + 1} clips beside the pictures and the page: {room_text(hero[0], len(ratios) + len(paid) + 1, env, **room_kw)}'})
        _count(spend, unsure_usd)                             # possibly charged: the item pictures after this step see it
        if not ratios and not paid and unsure:
            return refuse('no clip is asked: an earlier request may have been paid for and its id is unknown')
        if not ratios and not paid and report['failed']:
            report['customer_note'] = NO_ROOM_NOTE            # kept in the evidence; no screen reads it yet: the site is whole, the video was left out
            return refuse('no clip is asked: the repository has no room for it, and a video must never cost the site')
        if not ratios and not paid:
            return refuse(f'the cap of {site_art.MAX_BUILD_USD} USD of this build does not fit the clip: {earlier} spent before, {quoted} quoted now, '
                          f'{reserve} kept for the pictures still to come, {estimate_usd(ratios=CLIP["ratios"][:1])} for one clip')
        if len(ratios) + len(paid) + len(unsure) < len(CLIP['ratios']):
            report['failed'].append({'reason': f'the cap does not fit the clips for {CLIP["ratios"]}: only {[r for r in CLIP["ratios"] if r in paid or r in ratios]} is made'})
    except Exception as exc:  # noqa: BLE001 -- anything that stops the price or the provider from being read leaves the picture
        return refuse(f'{type(exc).__name__}: {str(exc)[:200]}')
    tick, started, first, total = _ticker(core), clock(), CLIP['ratios'][0], _build_wait(core)
    report['wait_seconds'] = round(total, 1)
    first_ok = None
    for ratio in [r for r in CLIP['ratios'] if r in paid or r in ratios]:
        if ratio != first and not first_ok:
            report['failed'].append({'ratio': ratio, 'reason': f'the {first} clip did not come back usable: the {ratio} clip is not bought (the page shows no video without it)'})
            break
        is_paid = ratio in paid
        counted = paid[ratio] if is_paid else estimate_usd(ratios=[ratio])
        left = total - (clock() - started)
        if left < MIN_WAIT_SECONDS and not is_paid:
            report['failed'].append({'ratio': ratio, 'reason': f'the {total:.0f} s that the clips may take together (the build keeps {BUILD_RESERVE_SECONDS} s for the site) are used: no further clip is asked'})
            break
        if not is_paid and (why := _stopped(core)):
            report['failed'].append({'ratio': ratio, 'reason': f'no clip is asked: {why}'})
            break
        _count(spend, counted)                 # counted BEFORE it is asked (as site_art.ask does), so a failure after the request still counts what may have been charged
        try:
            made = make_clip_file(studio, (hero[0], hero[1]), ratio=ratio, make=make, wait_seconds=max(left, MIN_WAIT_SECONDS), tick=tick)
        except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the hero picture stays
            code = getattr(exc, 'code', None)
            if code in NOT_SENT and not is_paid:
                _count(spend, -counted)        # the request was never sent: nothing may have been charged
            report['failed'].append({'ratio': ratio, 'reason': f'{type(exc).__name__}: {str(exc)[:300]}', **({'code': code} if code else {})})
            _LOG.warning('SITE_VIDEO_FALLBACK build=%s ratio=%s %s', build_id, ratio, str(exc)[:200])
            continue
        _count(spend, Decimal(made['report']['quoted_usd']) - counted)          # the price Google quoted for this very clip replaces the estimate
        files[made['path']] = (made['mp4'], 'video/mp4')
        report['clips'].append({**made['report'], 'path': made['path']})
        if ratio == first:
            first_ok = True
            core.site_video_content = made['content']
        else:
            core.site_video_content_portrait = made['content']
    return files
