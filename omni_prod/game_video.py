"""Google video for a game: ONE function, `make_clip`, for whoever builds the game (the owner 2026-12-22: "מאשר לך תחבר את הוידאו של הגוגל").

    from omni_prod.game_video import make_clip, VideoError
    clip = make_clip(plan.video, role='player-punch', first_frame=(png, 'image/png'), last_frame=None, references=(),
                     description='The fighter throws one fast punch and returns to the stance.', seconds=3)
    clip.data, clip.seconds, clip.quoted_usd, clip.request_id        # or VideoError with .code and .reason

`plan.video` (game_studio_art.ArtPlan) is None unless OMNI_GAME_VIDEO=owner and the build is the owner's own.

What is promised:
- the clip is the file Google returned, unchanged (its own sound included); what was measured in it is beside what was asked, and
  every difference is in `clip.problems`, never silent;
- a role of a build is paid for ONCE. Asking for the same role again, in a repair round or in a new attempt of the build, returns the
  clip that was paid for, even when the description changed. Another picture of the same movement needs another role name;
- nothing is sent without a price, with the spend switches off, or past the one cap of the build, pictures, video and music together
  (`MAX_BUILD_USD`, kept in the durable journal: providers/image_provider.BuildBudgetJournal);
- a failure is a VideoError. Nothing stands in for a clip that was not made.
"""
from __future__ import annotations

import base64
import os
import re
import time
from dataclasses import dataclass
from decimal import Decimal

from . import media_timing
from .providers.google_video import DEFAULT_RESOLUTION, PRICES, RESOLUTIONS

MODES = ('off', 'owner')
MAX_BUILD_USD = Decimal('20')          # the owner 2026-12-22: at most 20 USD of pictures, video and music together in one game
WAIT_SECONDS, POLL_SECONDS, STATUS_FAILURES = 900, 10.0, 5


class VideoError(RuntimeError):
    """`code`: input | consent | no_price | cap | spend_disabled | refused | rate_limited | unknown_outcome | failed | timeout | unusable.
    Only after `refused` and `rate_limited` may the same role be asked again as a new request; `timeout` and `unusable` ask again
    for the SAME paid clip; `unknown_outcome` and `failed` close the role.
    Code `held`: `may_buy` or `tick` refused the purchase, nothing was asked. `stopped`: `tick` ended the wait for a paid clip.
    `data`: the bytes of a clip that came and did not pass the check (cut, or not an MP4). They are never a result."""

    def __init__(self, code: str, reason: str, *, data: bytes | None = None) -> None:
        super().__init__(f'{code}: {reason}')
        self.code, self.reason, self.data = code, reason, data


@dataclass(frozen=True)
class Clip:
    role: str
    data: bytes                 # video/mp4
    seconds: float              # measured in the file
    width: int
    height: int
    audio: bool
    quoted_usd: Decimal         # what the request was quoted at; Google does not report the amount billed
    price_verified: bool        # False: the price was not read on Google's own page
    price_source: str
    request_id: str             # Google's interaction id
    sha256: str
    reused: bool                # True: paid for by an earlier request of this build, nothing was sent now
    problems: tuple[str, ...]   # asked against measured
    library: dict | None = None     # taken from the motion library (game_motion_library): where it came from; nothing was asked or paid


@dataclass(frozen=True)
class Studio:
    """What one build needs to ask for clips: the provider (its journal holds the build's cap) and the build."""
    provider: object
    build_id: str
    resolution: str = DEFAULT_RESOLUTION        # of every clip that does not ask for another (video_resolution)
    sleep: object = time.sleep
    clock: object = time.monotonic
    library: object = None          # game_motion_library.Library, or None: no clip is kept or looked for
    loops: object = None            # the Studio of the moving backgrounds when another provider than `provider` makes them (Google beside the Venice trial); same journal, so one cap
    loops_off: str = ''             # why there is none: the backgrounds stay still pictures


def video_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_VIDEO') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_GAME_VIDEO must be one of {list(MODES)}, not {raw!r}')
    return raw


def video_resolution(env=None) -> str:
    """The one resolution of the clips of a game: OMNI_GAME_VIDEO_RESOLUTION, or 720p (the owner 2026-12-22, providers/google_video.DEFAULT_RESOLUTION).
    Only a resolution with a price; any other value raises."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_VIDEO_RESOLUTION') or DEFAULT_RESOLUTION).strip().lower()
    if raw not in PRICES:
        raise ValueError(f'OMNI_GAME_VIDEO_RESOLUTION must be one of {list(PRICES)}, not {raw!r}')
    return raw


def video_enabled(account_id, env=None) -> bool:
    """Only the owner's own account, hard-coded (pricing.owner_account), and only with OMNI_GAME_VIDEO=owner."""
    if video_mode(env) == 'off':
        return False
    from .pricing import owner_account
    return owner_account(account_id)


# What the game engine makes by itself for a game it builds: it buys the motion clips and the moving backgrounds as video, and its kit and studio make the sounds and the music.
ENGINE_MADE = frozenset({'media.video.generate', 'media.audio.sfx', 'media.audio.music', 'media.audio.tts'})


def engine_made(account_id, prompt: str, env=None) -> frozenset:
    """ENGINE_MADE for an approved 2D game brief on an account whose games the engine films (the free engine, drawn pictures and video, all
    three on); else empty. Such a capability is no outside provider's work: it is not planned, so it is never priced, excluded or told to
    the writer as removed (bld_469bc517: "Removed by the customer: video generation" on a game whose characters move by video)."""
    from .game_free.flag import free_enabled
    from .game_studio_art import art_enabled
    from .intake.families import plans_3d, read_output_type
    if read_output_type(prompt) != 'game' or plans_3d(prompt.split('--- Approved project brief')[0]):
        return frozenset()
    if not (video_enabled(account_id, env) and free_enabled(account_id, env) and art_enabled(account_id, env)):
        return frozenset()
    return ENGINE_MADE


VIDEO_CONSENT = ('For video: the cartoon made from the photo, and pictures drawn from it, are sent to an external video generation provider, to make video clips '
                 'that animate the game\'s characters.')


def video_prefix(build_id: str) -> str:
    return f'{build_id}:game-video:'


def music_prefix(build_id: str) -> str:
    return f'{build_id}:game-music:'         # game_music.py; its pieces count under the same one cap


def budget_journal(inner, *, build_id: str, env, picture_cap: int, pictures_before: int = 0, cap_usd: Decimal = MAX_BUILD_USD, kind=None):
    """The journal of one game build, holding the one cap of its pictures, its video and its music. A picture counts at the highest configured Google
    picture price, or at the most one picture may cost (game_studio_art.MAX_IMAGE_USD) when no price is configured."""
    from .game_studio_art import MAX_IMAGE_USD, art_prefix
    from .providers.google_image import price, transparent_price
    from .providers.image_provider import BuildBudgetJournal
    known = [p for p in (price(env), transparent_price(env)) if p is not None]
    return (kind or BuildBudgetJournal)(inner, build_prefix=f'{build_id}:', picture_prefix=art_prefix(build_id), picture_cap=picture_cap,
                              picture_usd=max(known) if known else MAX_IMAGE_USD, video_prefix=video_prefix(build_id), cap_usd=cap_usd,
                              pictures_before=pictures_before, music_prefix=music_prefix(build_id))


def open_studio(build_id: str, *, env, journal, artifact_store, urlopen=None, sleep=time.sleep, account_id: str | None = None) -> Studio:
    """The provider the deployment chose for video (OMNI_MEDIA_PROVIDER_VIDEO, intelligence/media_providers.resolve), or a loud error."""
    from .intelligence.media_providers import media_registry, resolve
    from .providers.google_video import GoogleVideoProvider
    from .providers.venice_video import NAME as VENICE, RESOLUTION as venice_resolution, VeniceVideoProvider
    from .game_motion_library import Library, match_mode
    library = None if artifact_store is None or not account_id else Library(artifact_store, account_id=account_id, match=match_mode(env))          # a studio of no account keeps no library
    if str(env.get('OMNI_MEDIA_PROVIDER_VIDEO', '')).strip() == VENICE:          # the trial (providers/venice_video.py); any other name: below, as ever
        asked = str(env.get('OMNI_GAME_VIDEO_RESOLUTION') or '').strip().lower()
        if asked and asked not in PRICES and asked != venice_resolution:          # the trial asks its own size; a value nothing knows still raises
            raise ValueError(f'OMNI_GAME_VIDEO_RESOLUTION must be one of {[*PRICES, venice_resolution]}, not {asked!r}')
        venice = VeniceVideoProvider(env, journal=journal, artifact_store=artifact_store, urlopen=urlopen, sleep=sleep)
        journal.limit_video(*venice.trial_limits)
        # The owner 2026-12-27: the moving backgrounds are made by Google (a loop needs an end frame), under the SAME journal, so the one video cap above holds for both providers.
        loops, off = None, ''
        try:
            google = GoogleVideoProvider(env, journal=journal, artifact_store=artifact_store, urlopen=urlopen, sleep=sleep)
            loops = Studio(google, build_id, resolution=asked if asked in PRICES else DEFAULT_RESOLUTION, sleep=sleep)          # `asked` may be the trial's own size, which Google has no price for
        except ValueError as exc:          # no usable GEMINI_API_KEY: the characters are still bought, and the report says why no background moves
            off = str(exc)[:300]
        return Studio(resolve('video', media_registry([venice]), env), build_id, resolution=venice.resolution, sleep=sleep, library=library, loops=loops, loops_off=off)
    registry = media_registry([GoogleVideoProvider(env, journal=journal, artifact_store=artifact_store, urlopen=urlopen, sleep=sleep)])
    return Studio(resolve('video', registry, env), build_id, resolution=video_resolution(env), sleep=sleep, library=library)


def _picture(value, label):
    if value is None:
        return None
    try:
        data, mime = value
        return {'mime': mime, 'data': base64.b64encode(data).decode('ascii')}
    except (TypeError, ValueError):
        raise VideoError('input', f'{label} is (bytes, mime)') from None


def _named(exc) -> VideoError:
    """An error of the provider under one of the names above; its text passes the redaction layer."""
    from .capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
    from .model_policy import ModelPolicyViolation
    from .providers.google_video import GoogleVideoRefused
    from .providers.image_provider import AmbiguousSubmission, ProviderRateLimited, SubmissionCapReached
    from .secret_redaction import redact
    from .providers.google_video import NotSent
    if isinstance(exc, NotSent):
        return VideoError('held', redact(str(exc))[:400])
    for kinds, code in ((PermissionError, 'consent'), (SubmissionCapReached, 'cap'), (ProviderRateLimited, 'rate_limited'),
                        (ModelPolicyViolation, 'spend_disabled'), ((AmbiguousSubmission, CapabilityOutcomeUnknown), 'unknown_outcome'),
                        (CapabilityProviderFailure, 'refused'), (GoogleVideoRefused, 'unusable'), ((ValueError, LookupError), 'input')):
        if isinstance(exc, kinds):
            return VideoError(code, redact(str(exc))[:400], data=getattr(exc, 'data', None))
    return VideoError('unusable', redact(f'{type(exc).__name__}: {exc}')[:400])


def _wait(studio: Studio, handle, wait_seconds=None, tick=None):
    """Bounded: WAIT_SECONDS in all, or `wait_seconds` when the caller gives its own. A status that could not be read is asked again, at most
    STATUS_FAILURES times in a row. `tick` (optional) is called before every status request: it reports that the build is alive and returns a reason
    (a string) when the build must stop waiting, else None."""
    from .providers.google_video import GoogleVideoRefused
    limit = WAIT_SECONDS if wait_seconds is None else float(wait_seconds)
    end, failures = studio.clock() + limit, 0
    while True:
        if tick is not None and (why := tick()):
            raise VideoError('stopped', f'{why}; ask for the same role again to receive the clip (nothing is paid again)')
        try:
            state = studio.provider.poll(handle)
            failures = 0
        except GoogleVideoRefused as exc:
            failures += 1
            if failures >= STATUS_FAILURES:
                raise VideoError('timeout', f'{exc}; ask for the same role again to receive it (nothing is paid again)') from None
            state = None
        if state is not None and state.status == 'SUCCEEDED':
            return
        if state is not None and state.terminal:
            raise VideoError('failed', f'{getattr(studio.provider, "vendor", "Google")} ended the {studio.provider.kind} as {state.error_code}: {state.error_message}')
        if studio.clock() >= end:
            raise VideoError('timeout', f'the {studio.provider.kind} was not ready after {limit:.0f} seconds; ask for the same role again to receive it (nothing is paid again)')
        studio.sleep(POLL_SECONDS)


def _collect_only(studio: Studio, handle):
    """One status read, no waiting: the clip is taken when it is ready, and left (paid, in the journal) when it is not."""
    from .providers.google_video import GoogleVideoRefused
    try:
        state = studio.provider.poll(handle)
    except GoogleVideoRefused as exc:
        raise VideoError('timeout', f'{exc}; the clip is paid and in the build journal') from None
    if state.status == 'SUCCEEDED':
        return
    if state.terminal:
        raise VideoError('failed', f'{getattr(studio.provider, "vendor", "Google")} ended the clip as {state.error_code}: {state.error_message}')
    raise VideoError('timeout', 'the clip is not ready yet; it is paid and in the build journal')


@media_timing.timed          # E13: from the request to the received file; one clip or one piece of music
def bought(studio: Studio, requirement, key: str, wait_seconds=None, tick=None, *, may_buy=None, wait: bool = True):
    """(result, handle, quoted, reused) of the one paid request of `key`: sent now, or found in the journal and only received. Every failure is a VideoError.
    `may_buy`, `wait`, `wait_seconds` and `tick`: see make_clip."""
    provider = studio.provider
    deadline = None if wait_seconds is None else studio.clock() + float(wait_seconds)          # ONE deadline: the paid request, the polls, the file and its download
    limits = provider.step(deadline=deadline, clock=time.monotonic if deadline is None and tick is None else studio.clock, tick=tick, may_buy=may_buy)
    limits.__enter__()
    try:
        handle = provider.stored(key)
        reused = handle is not None
        if reused:
            media_timing.mark(provider, 'reused')
        if not reused:
            held = (tick() if tick is not None else None) or (may_buy() if may_buy is not None else '')
            if held:
                raise VideoError('held', held)
            try:
                quoted = provider.quote(requirement).maximum_cost_usd
            except RuntimeError as exc:         # GoogleVideoRefused: the price is unknown
                raise VideoError('no_price', str(exc)) from None
            handle = provider.submit(requirement, idempotency_key=key)
            media_timing.mark(provider, 'accepted')
        else:
            quoted = provider.journal.priced_at(key)
        try:
            if wait:
                _wait(studio, handle, None if deadline is None else max(0.0, deadline - studio.clock()), tick)
            else:
                _collect_only(studio, handle)
            return provider.collect(handle), handle, quoted, reused
        except Exception as exc:        # noqa: BLE001 -- the request was sent and no file came of it: said so, unless the provider says it gave the money back
            named = exc if isinstance(exc, VideoError) else _named(exc)
            raise (named if 'credits_refunded' in named.reason else VideoError(named.code, f'sent, no file, may be charged: {named.reason}'[:500], data=named.data)) from exc
    except VideoError:
        raise
    except Exception as exc:        # noqa: BLE001 -- every failure of the provider leaves here under a name, never as a missing file
        raise _named(exc) from exc
    finally:
        limits.__exit__(None, None, None)


def make_clip(studio: Studio, *, role: str, first_frame, description: str, seconds: int, last_frame=None, references=(),
              resolution: str | None = None, aspect_ratio: str = '16:9', shows_person: bool, consent: str | None = None, may_buy=None, wait: bool = True,
              wait_seconds=None, tick=None) -> Clip:
    """One clip. `first_frame`, `last_frame` and each of `references` (at most 6) are (bytes, mime) of a PNG, JPEG or WebP.
    3 to 15 whole seconds, or 3 to 10 with a last frame; the same picture first and last asks for a seamless loop.
    `resolution` None is the one of the build (`studio.resolution`); 720p, 1080p and 4k have a price. 16:9 or 9:16.
    Two threads may ask for different roles at the same time.
    `may_buy` is asked right before a NEW paid request and returns '' or why not (code `held`); a clip already bought is never asked about.
    `wait` False: a clip that is not ready now is left for later.
    `wait_seconds` (None: WAIT_SECONDS for the polls, and each request its own timeout) is ONE deadline for the whole call; `tick` (see _wait) reports the step is alive and ends it.
    `shows_person` has no default: True when a picture shows a real person or was drawn from a photo of one, and then `consent` is required."""
    from .capabilities import CapabilityRequirement
    from .providers.google_video import CAPABILITY
    if studio is None:
        raise VideoError('input', 'video is not on for this build (OMNI_GAME_VIDEO)')
    if not isinstance(role, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', role):
        raise VideoError('input', f'a role is 1 to 64 lowercase letters, digits and dashes, not {role!r}')
    resolution = studio.resolution if resolution is None else resolution
    if shows_person and str(consent or '').strip():          # the providers keep the first 300 characters beside a request: what a video request is for comes first
        consent = f'{VIDEO_CONSENT} {consent}'
    constraints = {'prompt': description, 'first_frame': _picture(first_frame, 'the first frame'), 'seconds': seconds, 'resolution': resolution,
                   'aspect_ratio': aspect_ratio, 'references': [_picture(r, 'a reference image') for r in references],
                   'shows_person': shows_person, 'consent': consent}
    if last_frame is not None:
        constraints['last_frame'] = _picture(last_frame, 'the last frame')
    requirement = CapabilityRequirement(id=f'game-video-{role}', key=CAPABILITY, purpose='a moving picture of the game', required=False, constraints=constraints)
    result, handle, quoted, reused = bought(studio, requirement, video_prefix(studio.build_id) + role, may_buy=may_buy, wait=wait, wait_seconds=wait_seconds, tick=tick)
    artifact = result.artifacts[0]
    facts, problems = artifact.metadata, []
    w, h, asked = facts['width'], facts['height'], RESOLUTIONS.get(resolution)
    asked = asked or getattr(studio.provider, 'sides', {}).get(resolution)
    if type(seconds) is int and abs(facts['seconds'] - seconds) > 0.5:
        problems.append(f'{seconds} seconds were asked and the file has {facts["seconds"]}')
    if asked and abs(min(w, h) - asked) > asked * 0.05:         # smaller or larger
        problems.append(f'{resolution} was asked and the file is {w}x{h}')
    if (w > h) != (aspect_ratio == '16:9'):
        problems.append(f'{aspect_ratio} was asked and the file is {w}x{h}')
    price = PRICES.get(resolution)
    price = getattr(studio.provider, 'clip_price', price)
    return Clip(role=role, data=result.payloads[0].data, seconds=facts['seconds'], width=w, height=h, audio=facts['audio'], quoted_usd=quoted,
                price_verified=bool(price and price.verified), price_source=price.source if price else '', request_id=handle.provider_task_id,
                sha256=artifact.sha256, reused=reused, problems=tuple(problems))
