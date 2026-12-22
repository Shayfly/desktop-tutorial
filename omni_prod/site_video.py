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
     2 MB, 10 s, 720p) and hero_video.check must accept it.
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
MAX_FRAMES = 240
DESCRIPTION = ('The picture, brought to life: the same scene, the same composition and the same colours, with only slow natural movement in it '
               '(water, light, clouds, steam, smoke, leaves or fabric, whatever this scene has). The camera does not move, or drifts very slowly. '
               'No person with a visible face, no text, no lettering, no logo and no new object appears. The first and the last frame are this picture, '
               'so the movement runs in a smooth loop.')


class SiteVideoError(RuntimeError):
    """The clip could not be made or used. The hero picture stays; `reason` is said in the build's evidence."""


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


def make_clip_file(studio, hero: tuple, *, ratio: str = '16:9', seconds: int | None = None, resolution: str | None = None, make=None) -> dict:
    """One clip of the hero picture as the platform's MP4. `hero` is (bytes, mime). Returns {'mp4', 'path', 'content', 'report'}; raises SiteVideoError."""
    from . import game_video as GV
    from .section_library import hero_video as HV
    seconds, resolution = int(seconds or CLIP['seconds']), resolution or CLIP['resolution']
    role = ROLE.format(ratio=ratio.replace(':', 'x'))
    try:
        clip = (make or GV.make_clip)(studio, role=role, first_frame=(hero[0], hero[1]), last_frame=(hero[0], hero[1]), description=DESCRIPTION,
                                      seconds=seconds, resolution=resolution, aspect_ratio=ratio, shows_person=False)
    except GV.VideoError as exc:
        raise SiteVideoError(f'Google: {exc.code}: {exc.reason}') from exc
    looped, loop = closed_loop(clip.data, seconds=clip.seconds)
    M = _motion()
    try:
        mp4 = M.platform_mp4(looped, seconds=clip.seconds, label='site video')
    except M.VideoError as exc:
        raise SiteVideoError(str(exc)) from exc
    carried, content = HV.carry(mp4, PATH_INDEX[ratio])
    report = {'role': role, 'ratio': ratio, 'seconds': round(clip.seconds, 2), 'bytes': len(mp4), 'sha256': hashlib.sha256(mp4).hexdigest(),
              'quoted_usd': str(clip.quoted_usd), 'price_verified': clip.price_verified, 'reused': clip.reused, 'request_id': clip.request_id,
              'asked_against_measured': list(clip.problems), 'loop': loop, 'audio_in_clip': clip.audio, 'basis': 'estimate: third-party price, not read at Google'}
    return {'mp4': mp4, 'path': carried.path, 'content': content, 'report': report}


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


def install(core, *, hero, spend: dict, studio_factory, build_id: str, planner_usd, env=None, make=None) -> dict:
    """The worker's step after site_art made the hero: asks for the clips CLIP names and records the outcome in `core.site_video`. Returns the
    files to carry ({path: (bytes, 'video/mp4')}). Never raises: a clip that could not be made leaves the picture and says why."""
    from . import site_art
    report = {'mode': 'owner', 'clips': [], 'failed': [], 'estimate_usd': str(estimate_usd())}
    core.site_video = report
    files: dict = {}
    if hero is None:
        report['failed'].append({'reason': 'the site has no generated hero picture to bring to life'})
        return files
    if planner_usd is None:
        report['failed'].append({'reason': 'what the capability planner already spent on this build could not be read: no clip is asked'})
        return files
    if spend is None or spend.get('stop'):
        report['failed'].append({'reason': f'no clip is asked: {(spend or {}).get("stop") or "the picture step did not finish"}'})
        return files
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
        paid = {r: p for r in CLIP['ratios'] if (p := paid_usd(studio, build_id, r)) is not None}
        quoted += sum(paid.values(), Decimal('0'))
        ratios = [r for r in CLIP['ratios'] if r not in paid]
        while ratios and not site_art.build_cap_allows(earlier + reserve, quoted, estimate_usd(ratios=ratios)):
            ratios.pop()
        if not ratios and not paid:
            report['failed'].append({'reason': f'the cap of {site_art.MAX_BUILD_USD} USD of this build does not fit the clip: {earlier} spent before, {quoted} quoted now, '
                                               f'{reserve} kept for the pictures still to come, {estimate_usd(ratios=CLIP["ratios"][:1])} for one clip'})
            return files
        if len(ratios) + len(paid) < len(CLIP['ratios']):
            report['failed'].append({'reason': f'the cap does not fit the clips for {CLIP["ratios"]}: only {[r for r in CLIP["ratios"] if r in paid or r in ratios]} is made'})
    except Exception as exc:  # noqa: BLE001 -- anything that stops the price or the provider from being read leaves the picture
        report['failed'].append({'reason': f'{type(exc).__name__}: {str(exc)[:200]}'})
        _LOG.warning('SITE_VIDEO_FALLBACK build=%s %s', build_id, report['failed'][-1]['reason'])
        return files
    for ratio in [r for r in CLIP['ratios'] if r in paid or r in ratios]:
        try:
            made = make_clip_file(studio, (hero[0], hero[1]), ratio=ratio, make=make)
        except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the hero picture stays
            report['failed'].append({'ratio': ratio, 'reason': f'{type(exc).__name__}: {str(exc)[:300]}'})
            _LOG.warning('SITE_VIDEO_FALLBACK build=%s ratio=%s %s', build_id, ratio, str(exc)[:200])
            continue
        files[made['path']] = (made['mp4'], 'video/mp4')
        report['clips'].append({**made['report'], 'path': made['path']})
        with getattr(site_art, 'SPEND_LOCK', _NO_LOCK):          # the one lock of the build's picture counts (site_art, PR #910); main has none: nothing else runs here yet
            spend['quoted'] = Decimal(spend['quoted']) + Decimal(made['report']['quoted_usd'])
        if ratio == '16:9':
            core.site_video_content = made['content']
        else:
            core.site_video_content_portrait = made['content']
    return files
