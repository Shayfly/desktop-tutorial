"""Depth for a free-form game's stages (E10, 2.5D; docs/research/E10_GAMES_2_5D_AND_3D_HE.md of #969). OMNI_GAME_DEPTH=owner; off by default.

A stage's picture stays what it is today: whole, opaque, the FAR layer. Two more pictures are asked for it, `mid` (what stands behind the walkway) and `near` (a low fringe at the
bottom of the screen), each on flat magenta (foliage is green, so the green key of the characters cannot be used) with the stage's own picture as the reference of the style. The kit
(studio.js) moves the three at three speeds; the near one is drawn over the game and never above the lowest thing the game drew.

What holds it:
  * it runs LAST, once, in the first round of a build: after the pictures and the motion clips. It takes only what they left of the files' ceiling, of MAX_IMAGES and of the money
    cap (the same _take_slot and _ask as every picture), and keeps the room of REPAIR_PICTURES pictures and of every clip that may still come;
  * each layer stands on its own: one that was not asked, failed or was refused is in `layers_failed` with its reason and in the log, and the good one of the same stage is kept;
    a drawing a little too tall is scaled down, not thrown away (key_layer);
  * it never raises for a picture, and never stops a build."""
from __future__ import annotations

import hashlib
import io
import logging
import re
import threading
import time
from types import SimpleNamespace

from . import game_studio_art as GA

LAYERS = ('mid', 'near')
PATH = 'assets/148ai-layer-{n}-{layer}.webp'                 # n: the stage's number, from 1, as in GA.STAGE_PATH
PATH_RE = re.compile(r'assets/148ai-layer-([1-9][0-9]*)-(mid|near)\.webp')
MAX_BYTES = 160_000                                          # one layer as carried: a stage's own picture may take 360,000
SIDES, QUALITIES = (1280, 1024, 896, 768), (85, 75, 65)
# Shares of the stage picture's height or area. ESTIMATES, not measured: to be tuned on the first real layers.
MAX_HEIGHT = {'mid': 0.60, 'near': 0.30}                     # a taller drawing hides what is behind it
# The image model draws over what it is asked (near is asked at a fifth; bld_469bc517 came back 38%, 38% and 32%): up to this share the drawing is scaled down to MAX_HEIGHT, keeping its
# proportions; above it the picture is not the layer that was asked for. Estimates, not measured.
FIT_HEIGHT = {'mid': 0.75, 'near': 0.40}
MIN_HEIGHT = 0.03
MIN_WIDTH = 0.50                                             # of BANDS equal columns, those with something in them: a lone tree or two far posts are not a layer
BANDS = 8
SPECK = 0.01                                                 # a row with less than this share of its width drawn is a speck (a stray dot, a butterfly), not the layer
MAX_WALL = 0.75                                              # of the mid layer's own rows: more is a wall that hides the stage behind it
MAX_COVER = 0.50                                             # at least half of the picture stays see-through
MIN_CLEAR_TOP = 0.90                                         # of the picture's upper edge: less means the ground was not the flat magenta
MAX_SOFT = 0.35                                              # of the drawing's pixels, the half transparent ones: more is a haze or a dirty edge, not objects
BASIS = 'estimate, not measured: to be tuned on the first real layers'
CLIP_SECONDS = (3, 8)                                        # what game_motion.draw_videos asks for: a character's clip, a moving background
KEPT_PICTURES = 5                                            # slots and room left for a repair round (game_motion.REPAIR_PICTURES)

_GROUND = ('on one flat, solid, bright magenta background (#ff00ff) that fills everything else: no sky, no scenery, no ground, no shadow, no haze, no gradient, '
           'and no pink, purple or magenta anywhere on the objects. Crisp clean edges.')
_WHAT = {
    'mid': ('the MIDDLE layer: a row of objects of this place that stand behind the walkway (trees, posts, fences, low buildings, whatever belongs there), with wide empty gaps between them, '
            'spread over the whole width, all standing on one straight horizontal line, at most half the picture tall'),
    'near': ('the NEAR layer: a low, uneven fringe of what is closest to the viewer (grass, leaves, stones, a low rail, whatever belongs there), spread over the whole width along the bottom edge, '
             'at most a fifth of the picture tall'),
}


def layer_prompt(english: str, n: int, layer: str, look: str | None = None) -> str:
    return '\n'.join([
        GA.style_anchor(english, look),
        f'The attached image is the background of stage {n} of this same game. Draw only {_WHAT[layer]}. Same place, same light, same colours, line and rendering as the attached image. '
        f'Seen straight from the side. No people, no animals, no characters, no text. Everything is {_GROUND}',
        GA.NEGATIVE])


def _fitted(cut, height: int):
    """The drawing scaled down to `height` rows with its own proportions, side by side (every second copy mirrored, as the kit lays a layer) over the width it had."""
    from PIL import Image
    w = cut.width
    small = cut.resize((max(1, round(w * height / cut.height)), height), Image.LANCZOS)
    out = Image.new('RGBA', (w, height))
    for k, x in enumerate(range(0, w, small.width)):
        out.paste(small.transpose(Image.FLIP_LEFT_RIGHT) if k % 2 else small, (x, 0))
    return out


def key_layer(data: bytes, layer: str, note: dict | None = None) -> tuple[bytes, float]:
    """(the layer as a WebP with alpha, cut to the rows it was drawn in; its height as a share of the picture's). ArtError when it is not a layer.
    A drawing taller than MAX_HEIGHT and at most FIT_HEIGHT is scaled down to MAX_HEIGHT (_fitted), and the share it was drawn at is put in `note['fitted_from']`."""
    import numpy as np
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            rgb = np.asarray(im.convert('RGB')).astype(np.int16)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise GA.ArtError(f'the {layer} layer is not an image: {type(exc).__name__}') from exc
    h, w = rgb.shape[:2]
    if abs((w / h) / (16 / 9) - 1) > 0.05:
        raise GA.ArtError(f'the {layer} layer is {w}x{h}: not the {GA.STAGE_RATIO} it was asked at')
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    dom = np.minimum(r, b) - g                                # magenta over green: the mirror of the green key (GA.key_pose)
    a = np.where(dom > 36, np.clip(np.rint(255 * (1 - (dom - 36) / 70)), 0, 255), 255).astype(np.int16)
    spill = np.maximum(dom - 8, 0) * (dom > 14)
    r, b = r - spill, b - spill
    top = float((a[:2] == 0).mean())
    if top < MIN_CLEAR_TOP:
        raise GA.ArtError(f'the {layer} layer has no flat magenta background: {top:.0%} of its upper edge was cleared by the key (at least {MIN_CLEAR_TOP:.0%})')
    shown = a > 40
    if not shown.any():
        raise GA.ArtError(f'the {layer} layer is empty after the key')
    rows = np.flatnonzero(shown.mean(axis=1) >= SPECK)
    if not rows.size:
        raise GA.ArtError(f'the {layer} layer is empty after the key: nothing but specks')
    y0, y1 = int(rows[0]), int(rows[-1]) + 1
    shown = shown[y0:y1]
    tall, wide, cover = (y1 - y0) / h, sum(bool(x.any()) for x in np.array_split(shown, BANDS, axis=1)) / BANDS, float(shown.sum()) / (h * w)
    soft = float(((a > 0) & (a < 230)).sum()) / float((a > 0).sum())
    if not MIN_HEIGHT <= tall <= FIT_HEIGHT[layer]:
        raise GA.ArtError(f'the {layer} layer is {tall:.0%} of the picture tall: {MIN_HEIGHT:.0%} to {MAX_HEIGHT[layer]:.0%} is allowed (up to {FIT_HEIGHT[layer]:.0%} is scaled down to fit)')
    if wide < MIN_WIDTH or cover > MAX_COVER:
        raise GA.ArtError(f'the {layer} layer spans {wide:.0%} of the width and covers {cover:.0%} of the picture: at least {MIN_WIDTH:.0%} and at most {MAX_COVER:.0%} are allowed')
    # the mid layer, and a near one that would be scaled: the height limit is what kept a tall solid band out of the near layer
    if (layer == 'mid' or tall > MAX_HEIGHT[layer]) and float(shown.mean()) > MAX_WALL:
        raise GA.ArtError(f'the {layer} layer is a wall: {float(shown.mean()):.0%} of its own rows is filled (at most {MAX_WALL:.0%})')
    if soft > MAX_SOFT:
        raise GA.ArtError(f'the {layer} layer is {soft:.0%} half transparent (at most {MAX_SOFT:.0%}): a haze or dirty edges, not objects')
    cut = Image.fromarray(np.stack([r, g, b, a], axis=-1).clip(0, 255).astype(np.uint8)[y0:y1], 'RGBA')
    if tall > MAX_HEIGHT[layer]:
        if note is not None:
            note['fitted_from'] = round(tall, 4)
        tall = MAX_HEIGHT[layer]
        cut = _fitted(cut, max(1, round(tall * h)))
    for side in SIDES:
        fit = cut if w <= side else cut.resize((side, max(1, round(cut.height * side / w))), Image.LANCZOS)
        for quality in QUALITIES:
            out = io.BytesIO()
            fit.save(out, format='WEBP', quality=quality, method=4)
            if out.tell() <= MAX_BYTES:
                return out.getvalue(), round(tall, 4)
    raise GA.ArtError(f'the {layer} layer does not fit {MAX_BYTES} bytes even at {SIDES[-1]} px')


def _clips_to_come(report: dict) -> tuple[int, int]:
    """(motions, moving backgrounds) a later round may still ask for: the ones that failed and are OPEN (game_motion), and the ones never asked because there was no room for them.
    A clip the video cap of the build does not pay for is not one of them: the cap is of the whole build, so no later round buys it."""
    from . import game_motion as GM
    left = [x for x in (report.get('video') or {}).get('not_asked') or [] if not str(x.get('reason') or '').startswith(GM.VIDEO_CAP)]
    motions = {(x.get('role'), x.get('motion')) for x in report.get('motions_failed', []) if x.get(GM.OPEN)} | {(x['role'], x.get('motion')) for x in left if 'role' in x}
    loops = {x.get('stage') for x in report.get('live_failed', []) if x.get(GM.OPEN)} | {x['stage'] for x in left if 'stage' in x}
    return len(motions), len(loops)


def _still_to_come(report: dict) -> int:
    """The room of those clips, each at its worst case: motion clips come before layers."""
    from . import game_motion as GM
    motions, loops = _clips_to_come(report)
    return GM.worst_case_chars(motions, loops) + motions * GA.chars_of(GM.CLIP_MAX_BYTES)


def _pictures_affordable(provider, studio, report: dict) -> int | None:
    """How many pictures the build's money cap still pays for, after the clips that may still come and the pictures kept for a repair. None: the provider has no journal with a cap."""
    from . import game_roster as R
    payer = studio if studio is not None else SimpleNamespace(provider=provider)
    money = R.money_left(payer, KEPT_PICTURES)
    if money is None:
        return None
    motions, loops = _clips_to_come(report)
    if studio is not None:
        money -= motions * (R.clip_usd(studio, CLIP_SECONDS[0]) or 0) + loops * (R.clip_usd(getattr(studio, 'loops', None) or studio, CLIP_SECONDS[1]) or 0)
    return max(0, int(money // payer.provider.journal.picture_usd))


def draw_layers(provider, art, *, build_id: str, chars_limit: int, held_chars: int = 0, budget_s: float = GA.ART_BUDGET_S, time_left=None, progress=None, stop=None, studio=None, only=None) -> None:
    """Both layers of every stage that has room for both, in the order of the stages. What was made is in art.files and report['layers'], the rest in report['layers_failed']."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from . import game_motion as GM
    rep, log = art.report, logging.getLogger(__name__)
    if 'layers' in rep:
        return                                                # once in a build
    rep['layers'], rep['layers_failed'] = [], []
    if not art.stages:
        return

    def fail(n, layer, reason, asked):
        rep['layers_failed'].append({'stage': n, 'layer': layer, 'reason': reason, 'asked': asked})
        log.warning('GAME_LAYER_MISSING build=%s stage=%s layer=%s asked=%s: %s', build_id, n, layer, asked, reason)

    left = time_left() if callable(time_left) else None
    if left is not None:
        budget_s = min(budget_s, left)
    room = GM.room_chars(art, chars_limit) - held_chars - KEPT_PICTURES * GA.chars_of(GA.MAX_SPRITE_BYTES) - _still_to_come(rep)
    with art.lock:
        used = GA._used(art, provider, build_id)
    slots, money = GA.MAX_IMAGES - KEPT_PICTURES - len(used) - art.extra, _pictures_affordable(provider, studio, rep)
    jobs, full = [], None
    for n in range(1, len(art.stages) + 1):
        if only is not None and n not in only:                  # an addition to a built game (game_free/continue_game.py): its new pictures only
            continue
        fresh = sum(1 for x in LAYERS if f'layer-{n}-{x}' not in used)          # one an earlier attempt of this build paid for holds its slot already
        if full is None and budget_s <= 0:
            full = 'the build has no time left for optional pictures'
        elif full is None and fresh and slots < fresh:
            full = f'of the {GA.MAX_IMAGES} pictures of a game, {KEPT_PICTURES} are kept for a repair and the rest are taken'
        elif full is None and money is not None and money < fresh:
            full = 'the money cap of the build has no more left for them (the motion clips still to come and the pictures kept for a repair are counted first)'
        elif full is None and room < len(LAYERS) * GA.chars_of(MAX_BYTES):
            full = f'no room left in the files of the game (the ceiling is {chars_limit:,} characters; the motion clips and the pictures still to come are counted first)'
        if full is not None:
            for layer in LAYERS:
                fail(n, layer, full + ': not asked', False)
            continue
        money = None if money is None else money - fresh
        slots, room = slots - fresh, room - len(LAYERS) * GA.chars_of(MAX_BYTES)
        jobs += [(n, layer) for layer in LAYERS]
    if not jobs:
        return
    deadline = time.monotonic() + budget_s
    refs = {n: GA.strip_photo(*art.files[art.stages[n - 1]]) for n in {j[0] for j in jobs}}          # as PNG: a stage is kept as WebP

    asking, halted = threading.Lock(), []

    def stopped() -> bool:
        """The owner's stop and the build's time limit, asked before every request that costs; what was raised is raised again on the build's own thread."""
        with asking:
            if not halted and callable(stop):
                try:
                    stop()
                except BaseException as exc:                  # noqa: BLE001 -- re-raised below
                    halted.append(exc)
            return bool(halted)

    def one(job):
        n, layer = job
        key, note = f'layer-{n}-{layer}', {}
        if stopped():
            return False, 'the build was stopped: not asked', note
        if time.monotonic() >= deadline:
            return False, 'not done within the time for optional pictures: not asked', note
        if not GA._take_slot(art, provider, build_id, key):
            return False, f'over the cap of {GA.MAX_IMAGES} generated pictures per game: not asked', note
        try:
            data, _mime = GA._ask_retry(provider, new_key=False, deadline=deadline, build_id=build_id, role=key, purpose=f'game stage {layer} layer', ratio=GA.STAGE_RATIO,
                                        prompt=layer_prompt(art.english or 'a 2D game', n, layer, art.look), photo=refs[n], shows_person=False, note=note, spend=art.spend, lock=art.lock)
            return True, key_layer(data, layer, note), note
        except Exception as exc:                              # noqa: BLE001 -- recorded with its reason: the stage stays flat
            from .verification_verdict import reraise_control
            reraise_control(exc)
            return False, f'{type(exc).__name__}: {str(exc)[:240]}', note
        finally:
            GA._settle_slot(art, key, note)

    made = {}
    pool = ThreadPoolExecutor(max_workers=GA.ART_PARALLEL, thread_name_prefix='game-layer')
    futures = {pool.submit(one, j): j for j in jobs}
    try:
        try:
            for f in as_completed(futures, timeout=budget_s + GA.ART_DRAIN_S):          # a request already sent is paid for: it is waited for
                made[futures[f]] = f.result()
                if stopped():
                    raise halted[0]
                if callable(progress):
                    try:
                        progress()
                    except Exception as exc:                  # noqa: BLE001 -- a sign of life that failed does not lose pictures already paid for
                        from .verification_verdict import reraise_control
                        reraise_control(exc)
                        log.exception('GAME_LAYERS_PROGRESS build=%s', build_id)
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        try:
            GA._cost(art, provider, build_id)
        except Exception:                                     # noqa: BLE001 -- the journal could not be read: neither the stop on its way out nor the paid layers are lost for it
            log.exception('GAME_LAYERS_COST build=%s', build_id)
    for n in sorted({j[0] for j in jobs}):
        got = {layer: made.get((n, layer), (False, 'its request did not come back in time', {'requested': True})) for layer in LAYERS}
        for layer, (ok, value, note) in got.items():
            if not ok:
                fail(n, layer, value, bool(note.get('requested')))          # the other layer of the stage, when it is good, is kept: it was paid for and is drawn on its own
            else:
                data, tall = value
                path = PATH.format(n=n, layer=layer)
                art.files[path] = (data, 'image/webp')
                fitted = {'fitted_from': note['fitted_from']} if 'fitted_from' in note else {}
                if fitted:
                    log.warning('GAME_LAYER_FITTED build=%s stage=%s layer=%s: drawn %.0f%% of the picture tall, scaled to %.0f%%', build_id, n, layer, 100 * fitted['fitted_from'], 100 * tall)
                rep['layers'].append({'stage': n, 'layer': layer, 'path': path, 'h': tall, **fitted, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'quoted_usd': note.get('quote'), 'basis': BASIS})


def page_layers(rows, held) -> list:
    """window.__art.layers from the rows of a report or of .omni/art.json: one entry per stage up to the last that has them, null or {mid: {path, h}, near: {path, h}} (either alone when the other was refused). A path that `held` does not hold raises."""
    by: dict = {}
    for x in rows or []:
        m = PATH_RE.fullmatch(str(x.get('path'))) if isinstance(x, dict) else None
        if not m or int(m[1]) != x.get('stage') or m[2] != x.get('layer'):
            raise ValueError(f'a layer is {{stage, layer, path, h}} with the path of its own stage and layer, not {x!r}')
        if x['path'] not in held:
            raise ValueError(f'the game names the layer {x["path"]!r} and does not hold it')
        by.setdefault(x['stage'], {})[x['layer']] = {'path': x['path'], 'h': x.get('h')}
    out = [by.get(n) for n in range(1, max(by, default=0) + 1)]
    return check(out, stages=None)


def check(layers, *, stages: int | None) -> list:
    if not isinstance(layers, list) or (stages is not None and len(layers) > stages):
        raise ValueError('art layers is a list with one entry per stage at most: null, or {mid, near}, either alone')
    for n, entry in enumerate(layers, 1):
        if entry is None:
            continue
        if not isinstance(entry, dict) or not entry or not set(entry) <= set(LAYERS):
            raise ValueError(f'the layers of a stage are one or both of {list(LAYERS)}, or null, not {entry!r}')
        for layer, d in entry.items():
            h = d.get('h') if isinstance(d, dict) else None
            if not isinstance(d, dict) or set(d) != {'path', 'h'} or d['path'] != PATH.format(n=n, layer=layer) or isinstance(h, bool) or not isinstance(h, (int, float)) or not 0 < h <= MAX_HEIGHT[layer]:
                raise ValueError(f'a layer is {{path: {PATH.format(n=n, layer=layer)}, h: up to {MAX_HEIGHT[layer]}}}, not {d!r}')
    return layers


def asset_paths(art: dict) -> list:
    return [d['path'] for entry in (art.get('layers') or []) if entry for d in entry.values()]


def file_entries(report: dict) -> dict:
    """The keys .omni/art.json gets when the build asked for layers (and only then)."""
    return {k: list(report.get(k) or []) for k in ('layers', 'layers_failed')} if 'layers' in report else {}
