"""Generated art for a free-form game (owner 2026-12-12): a CARTOON hero made from the customer's photo, and illustrated stage backgrounds.

Both go through the platform's one image seam (`providers.image_provider.build_image_provider`: Google today, with its durable journal,
idempotency key, spend switch and unknown-price rule). This module only decides WHAT is asked, WHETHER it may be asked, and what is said
afterwards. Nothing here draws or invents a picture: a picture is either what the provider returned (checked and fitted to the page's
weight) or it is absent and the report says so (no fake art is portrayed as generated).

Privacy (a child's photo is personal data): the photo is sent to the external provider ONLY when `consent` names who agreed, and the
caller gives that only for the owner's own account (`art_enabled`). With a photo and no consent nothing is sent, no hero is made, and the report
says `photo.sent = false` and why. The report records the photo's sha256 and the consent text, never its bytes.

Cost: the provider's quote is read before each call; an unpriced, unreadable, negative or non-finite quote is refused, and so is one over MAX_IMAGE_USD for a picture or
past MAX_BUILD_USD for the art of one build (fail closed, nothing is sent). The owner's own runaway bound (25 USD, 400 calls, `pricing.FOUNDER_SAFETY_*`) still applies
around it. At most 1 hero and STAGES backgrounds are asked: 6 calls.

The hero is drawn on a flat chroma-key green (#00ff00) because the model returns no transparency: the kit keys the green out in the browser
(studio.js `g.hero()`), so the picture needs no image editor on the worker.

Every other visual (the owner 2026-12-20: "גוגל יצייר את הכול ... מסכים לו להוסיף עד 20 פריטים, אויבים רקעים ואת כל מה שצריך"): the game model names the
sprites its game needs in its answer (`sprites`: role, kind, look; `parse_sprites`), and `draw_sprites` asks the provider for each one as a TRANSPARENT
picture (the transparent model and check of omni_prod/game_kit/art.py, reused: `check_image`), in one style: every prompt of the game starts with the same
`style_anchor`, and with OMNI_GAME_ART_REFERENCE=player (game_kit.art.reference_mode, default off) the hero is sent as a reference image. The game draws
a sprite with g.drawSprite(c, role, x, y, h, opts, fallback): the generated picture when there is one, the code-drawn `fallback` only when that role fell
back. At most MAX_IMAGES (40) pictures per game, the hero and the stage backgrounds included (`_take_slot`, in code): a role past the cap is drawn in code
and the report says so. The idempotency key is the build and the role, so a repair round (the same ArtResult) and a resumed build (the provider's
journal) pay nothing again. The report lists every role: its source (google or fallback), the reason of a fallback and its quoted_usd.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from dataclasses import dataclass, field
import re
import threading
import time
from decimal import Decimal

from . import game_moves as MV
from .image_prompt import IMAGE_CAPABILITY, NEGATIVE, english_for
from .outside_fault import outside

ART_MODES = ('off', 'owner')
STAGES = 5
HERO_PATH, STAGE_PATH = 'assets/148ai-hero-1.{ext}', 'assets/148ai-stage-{n}.{ext}'
EXT = {'image/webp': 'webp', 'image/jpeg': 'jpg', 'image/png': 'png'}
STAGE_MOODS = ('bright morning, the first easy area, fresh colours', 'busy midday, open and colourful, lots of life',
               'golden sunset, the tension rising, long shadows', 'night, glowing lights and deep blues, a little dangerous',
               'the dramatic final arena, epic light, a sense of climax')
MAX_PHOTO_SIDE = 1024
MAX_IMAGE_BYTES = 360_000          # one picture as carried: six of them stay under the repository's size bound
# Spend caps, checked BEFORE each request on the provider's own quote (fail closed: an unpriced quote is refused, so nothing is sent without a number).
# Per image 0.20 USD and per build 1.50 USD (1.00 until 2026-12-21): the build's own cap is 2 USD for a customer (pricing), but this module runs only for the owner's account; the owner's account
# is exempt from that cap and keeps only the runaway bound (25 USD, 400 calls), so these two are this module's own, not a restatement of pricing.
# A picture over the cap is refused before any request once the quoted total would pass MAX_BUILD_USD, and the report says so.
MAX_IMAGE_USD, MAX_BUILD_USD = Decimal('0.20'), Decimal('1.50')
# The owner 2026-12-20: at most 20 generated pictures per game, the hero and the stage backgrounds included; raised to 40 by the owner 2026-12-21 ("אם זה בעיה,
# אז תגדיל את זה ל-40 ציורים"), owner's account only (this module runs only when OMNI_GAME_FREE_ART is on). At the worker's approved 0.0336 USD a picture
# 40 of them quote 1.344 USD (an estimate), which MAX_BUILD_USD of 1.00 would have cut at the 30th picture (29 x 0.0336 = 0.9744, 30 x 0.0336 = 1.008). So MAX_BUILD_USD is 1.50:
# the owner 2026-12-21: 40 pictures; 1.50 USD derives from that order (estimate: 1.344 USD at most, by the picture price in code). Not raised past 1.50; MAX_IMAGE_USD and pricing.FOUNDER_SAFETY_* are untouched.
MAX_IMAGES = 40
SPRITE_KINDS = ('hero', 'enemy', 'boss', 'obstacle', 'collectible', 'powerup', 'projectile', 'npc', 'prop', 'pose')
# The pose series of the hero (owner's account only, like every picture here): the hero is the idle pose, and these four are the same character in other poses. Each is
# a sprite of kind 'pose' whose role is `<hero role>-<suffix>`; it is ALWAYS sent the hero picture as its reference (whatever OMNI_GAME_ART_REFERENCE says), and they
# count inside MAX_IMAGES. The floor below is checked at import: one hero, the stage backgrounds and the poses never take more than MAX_IMAGES - OTHER_FLOOR, so
# enemies, obstacles and items keep OTHER_FLOOR pictures in a game with ONE hero (a constant, not a default: raising MAX_POSES past it raises at import). A pose series is
# asked only for a game with one hero (_pose_refusal); a hero added after the poses were paid is under the ordinary cap of MAX_IMAGES, with no floor promise.
POSE_SUFFIXES = ('walk-a', 'walk-b', 'jump', 'action')
MAX_POSES = len(POSE_SUFFIXES)
OTHER_FLOOR = 10
if 1 + STAGES + MAX_POSES + OTHER_FLOOR > MAX_IMAGES:
    raise ValueError(f'the hero, {STAGES} backgrounds and {MAX_POSES} poses leave fewer than {OTHER_FLOOR} of the {MAX_IMAGES} pictures for the rest of the game')
SPRITE_PATH = 'assets/148ai-sprite-{role}.png'
ROLE_RE = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')      # fullmatch: '$' would let 'bat\n' through
MAX_ROLE_CHARS, MAX_LOOK_CHARS = 24, 300
MAX_SPRITE_BYTES = 160_000         # one sprite as carried: 5 stages, a hero and 14 sprites stay under 4.5 MB
SPRITE_SIDES = (512, 384, 320, 256)
# The coordinator's review of #842 (S7): the sprites of one round are asked at most ART_PARALLEL at a time and within ART_BUDGET_S seconds of wall
# clock; a role not done by then is drawn in code (its reason says so) and the build goes on. A later round reuses a picture that landed late.
ART_PARALLEL, ART_BUDGET_S = 4, 240.0
# The owner 2026-12-23 (no limit that gets a build stuck): a round of many sprites gets more than ART_BUDGET_S, ART_SECONDS_PER_PICTURE for every wave of ART_PARALLEL
# requests, as far as the build has time for it (sprite_budget). A request already sent when the time ends is paid for: it is waited for, up to ART_DRAIN_S (one
# request of the connector ends within 180 s). Both numbers are estimates, not measured.
ART_SECONDS_PER_PICTURE, ART_DRAIN_S = 60.0, 200.0
ART_PROGRESS_EVERY_S = 30.0          # a picture that ends this long after the build last heard from the round is said to it (the progress window of the owner's build)
ART_NOT_DONE = ('not done within the art budget', 'its request of an earlier round is still in flight')      # a later round reuses the picture if it lands


def sprite_budget(n: int, parallel: int = ART_PARALLEL, room: float | None = None) -> float:
    """The seconds a round may go on SENDING requests for `n` sprites. `room`: the seconds the build has for optional work; never less than ART_BUDGET_S."""
    scaled = max(ART_BUDGET_S, -(-n // parallel) * ART_SECONDS_PER_PICTURE)
    return scaled if room is None else min(scaled, max(ART_BUDGET_S, room))


@dataclass
class ArtPlan:
    """What the worker decided for one build: the provider, the translator (the build's own gateway), the customer's photo and the consent
    for it (None without either). The art itself is made lazily, once, by the builder (the repair rounds reuse it: no second spend)."""
    provider: object
    translate: object
    photo: tuple | None = None
    consent: str | None = None
    photo_note: str | None = None        # why no photo was sent when the customer gave pictures (several, or none of them marked as the person)
    video: object = None                 # game_video.Studio for game_video.make_clip; None unless OMNI_GAME_VIDEO=owner and the build is the owner's
    look: str | None = None              # the look the customer asked for (game_look.LOOKS), for every picture of the game; None: STYLE, as always
    look_note: str | None = None         # what the report says about the look (two looks asked, an approved hero drawn in another one)
    video_consent: str | None = None     # the recorded consent, only when the answer on the screen includes motion clips (photo_consent): without it no clip is asked of anything drawn from the photo
    photos_allowed: tuple | None = None  # the customer's pictures the game may carry, when one or more were left out of it (photo_consent.for_build); None: none was
    ready_hero: tuple | None = None      # (bytes, mime) of the hero the owner approved in the preview (game_hero_preview): used as is, no second request, no second spend
    characters: object = None            # game_motion_library.Characters: drawn characters kept for later builds; None unless the motion library is on for this build
    line: object = None                  # rights_product.Meaning.game_line: the English line is looked at once, before it opens any request; None: the line as it is


class ArtError(RuntimeError):
    """The art could not be made; the caller says so and does not portray anything else as generated."""


def art_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_GAME_FREE_ART') or 'off').strip().lower()
    if raw not in ART_MODES:
        raise ValueError(f'OMNI_GAME_FREE_ART must be one of {list(ART_MODES)}, not {raw!r}')
    return raw


def sheets_mode(env=None) -> str:
    """OMNI_GAME_SHEETS: 'off' (default) or 'on'. The animation sheets cost money (step 1: at most 2 pictures a game, the hero's, on top of the others, inside the same cap of MAX_IMAGES and MAX_BUILD_USD), so they
    are asked only when the owner's environment says so, and only where the art itself is on (art_enabled). Any other value raises: a flag is never read as off by accident."""
    raw = ((os.environ if env is None else env).get('OMNI_GAME_SHEETS') or 'off').strip().lower()
    if raw not in ('off', 'on'):
        raise ValueError(f'OMNI_GAME_SHEETS must be one of [\'off\', \'on\'], not {raw!r}')
    return raw


def art_enabled(account_id, env=None) -> bool:
    """May THIS account's free-form game get generated art (and its photo go to the provider)? `owner` is the owner's own account,
    hard-coded (pricing.owner_account), never an operator list."""
    if art_mode(env) == 'off':
        return False
    from .pricing import owner_account
    return owner_account(account_id)


def consent_text(account_id, *, video: bool = False) -> str:
    """What is recorded as the consent for a photo, after the question was answered on the screen (photo_consent): the owner's own account, for this one game. Written here so the text has one source.
    `video`: the answer includes motion clips."""
    from .photo_consent import VERSION
    # The provider connector keeps only the first 300 characters of this text beside each request that shows a person (providers/google_image.py: reference_consent[:300]), so the sentence
    # about the answer, the reference and the pose series comes FIRST; the rest follows. tests/test_game_free_poses.py reads the real record.
    return (f'the owner (account {account_id}) agreed on screen ({VERSION}: {"drawing and video clips" if video else "drawing only, no clips"}), this game only. The cartoon (not the photo) may be sent to the image provider as the reference '
            f'of the game\'s other pictures, including the pose series, up to {MAX_IMAGES} pictures per game. The photo itself is sent to make the cartoon hero: once in the preview (whether or not '
            f'you approve the cartoon afterwards; retrying the same preview does not send it again unless the provider refused or rate-limited that attempt), and once more in every build that '
            f'starts without an approved preview. By the settings the reference may also be used for the game\'s characters, enemies and objects. When video is on, the cartoon and pictures '
            f'drawn from it may also be sent to an external video generation provider, which makes video clips that animate the game\'s characters')


STYLE = ('polished 2D cartoon game art, one consistent set: thick clean dark outlines, soft cel shading, a bright saturated palette, '
         'light from the top left, the same proportions and rendering in every picture')


def style_anchor(english: str, look: str | None = None) -> str:
    """The first line of EVERY picture's prompt in one game (the hero, the backgrounds, the sprites): the same words verbatim, so the pictures are asked as one set."""
    if look is not None:
        from .game_look import style
        return f'Art style for every picture of this game ({english.rstrip(".")}): {style(look)}'
    return f'Art style for every picture of this game ({english.rstrip(".")}): {STYLE}.'


def hero_prompt(english: str, look: str | None = None, *, cartoon_only: bool = False) -> str:
    into, drawn = (('a full-body 2D cartoon game character', 'thick clean outlines, soft cel shading, a big head') if look is None
                   else ('a full-body game character in exactly this art style', 'natural proportions'))          # in a look the customer asked for, none of the cartoon's own words
    return (style_anchor(english, look) + '\n'
            f'Turn the person in the attached photo into {into}: keep the face, hair, skin tone and expression recognisable and friendly, '
            f'{drawn}, a simple outfit that fits this game: ' + english.rstrip('.') + '. '
            'Standing, facing right, the whole body in view. ' + NO_GEAR + ' The background is one flat, solid, bright green (#00ff00), with no ground, no shadow and nothing else. ' + NEGATIVE + _cartoon_line(cartoon_only))


def _cartoon_line(cartoon_only: bool) -> str:
    from .game_look import CARTOON_ONLY
    return '\n' + CARTOON_ONLY if cartoon_only else ''


# The walkway every stage background is ASKED to have (owner 2026-12-21, plan step 1): the band of the picture, as fractions of its height from the top, where the characters
# stand. It is what the REQUEST to Google says, declared in .omni/art.json per stage (walk_top, walk_bottom) with WALK_BASIS; nobody measured the picture.
WALK_TOP, WALK_BOTTOM = 0.67, 0.95
WALK_BASIS = 'declared by the request to Google, not measured'
# The aspect ratio every stage background is ASKED at (one picture per stage, whatever the screen). The kit draws it as a cover fit anchored to the BOTTOM (art.js backdrop), so the
# walkway band stays visible on any screen; declared in .omni/art.json per stage (stage_ratio) and what the connector receives is checked against it.
STAGE_RATIO = '16:9'
# The note every picture of a character carries (hero, pose, friendly character), with NO exception (the owner's basketball build, 2026-12-21: a hero holding a ball in his picture and a moving ball
# beside him are two balls): what the game moves separately is its own picture (a ball is an item of its own), never part of a character.
NO_GEAR = ('The ball, the hoop or the goal, and any vehicle or weapon that the game moves separately are separate objects and are NEVER drawn in a character picture, '
           'not even held in the hand or at the foot.')
# The note every obstacle or prop carries: a big object (a goal, a gate) drawn from the side, flat, standing on the floor line and no bigger than OBJECT_MAX_RATIO heroes tall.
OBJECT_MAX_RATIO = 2
OBJECT_NOTE = (f'Seen straight from the side, flat (no three-quarter view, no perspective), standing on a flat ground line at the bottom of the picture, '
               f'and at the scale it has next to the hero: at most {OBJECT_MAX_RATIO} times the height of the hero.')


def stage_prompt(english: str, n: int, total: int, look: str | None = None) -> str:
    mood = STAGE_MOODS[-1] if n == total else STAGE_MOODS[min(n, len(STAGE_MOODS)) - 1]          # the last stage of the game, however many, is its finale
    kind, scene, ground = (('An illustrated', 'Wide painterly cartoon scene', 'a painted street') if look is None else ('A', 'Wide scene in exactly this art style', 'a street'))
    return (style_anchor(english, look) + '\n'
            f'{kind} side-scrolling game background for this game: {english.rstrip(".")}. Stage {n} of {total}: {mood}. '
            f'{scene} with layered depth (far hills or skyline, middle ground), no characters, no UI. '
            f'The ground the characters walk on is ONE continuous, flat, empty walkway that runs the whole width of the picture and fills the band from {WALK_TOP:.0%} to {WALK_BOTTOM:.0%} of the picture height '
            f'measured from the top (the lower third): {ground}, floor or path seen from the side with texture, markings and soft shadow, and NOTHING standing on it or crossing it: '
            'no objects, no posts, no stalls, no people, no steps and no gaps. ' + NEGATIVE)


_KIND_WORDS = {'hero': 'the hero (the character the player controls)', 'enemy': 'an enemy', 'boss': 'a boss enemy, bigger and more menacing',
               'obstacle': 'an obstacle', 'collectible': 'a collectible item', 'powerup': 'a power-up item', 'projectile': 'a projectile',
               'npc': 'a friendly character', 'prop': 'a prop of the world', 'pose': 'the hero (the same character the player controls) in another pose'}
_ISOLATED = ('isolated on a fully transparent background, nothing behind it: no scenery, no backdrop, no floor, no shadow, no frame, no border, '
             'no checkerboard pattern')


# A pose is NOT asked as a transparent picture (reference + transparency is not documented by Google): it is drawn on a flat green like the hero and keyed out here (key_pose).
_GREEN = 'on one flat, solid, bright green background (#00ff00): no ground, no shadow, no scenery, no frame, nothing else, and no green anywhere on the character'


FACING_RIGHT = ('A character or a creature faces right (face, chest and feet toward the right edge of the picture), unless the description above asks for a front view, a view from above '
                'or another direction.')


def sprite_prompt(english: str, kind: str, look: str, *, reference: bool = False, art_look: str | None = None, cartoon_only: bool = False) -> str:
    """<style anchor>\n<what this sprite is>[\n<reference note>]\n<negative>: a sprite names its SUBJECT only (a prompt that describes a scene defeats
    a transparent background, game_kit.art)."""
    lines = [style_anchor(english, art_look),
             f'One game sprite: {_KIND_WORDS[kind]} of this game, {look.strip().rstrip(".")}. Side view, centred, the whole subject with an empty margin '
             f'around it, {_ISOLATED if kind != "pose" else _GREEN}.']
    if kind in MV.PEOPLE_KINDS:
        lines.append(FACING_RIGHT)
    if kind in ('hero', 'pose', 'npc'):
        lines.append(NO_GEAR)
    if kind in ('obstacle', 'prop'):
        lines.append(OBJECT_NOTE)
    if kind == 'pose':
        if not reference:
            raise ValueError('a pose is always asked with the hero as its reference')
        lines.append('The attached image is the hero of this same game. Draw the SAME character: the same face, hair, outfit, colours, proportions, line and rendering; '
                     'only the pose changes. Same side view facing right, the same scale, the feet on the same baseline.')
    elif reference:
        lines.append('The attached image is the hero of this same game: match its art style, line, rendering and palette'
                     + ('.' if kind == 'hero' else '; draw this subject, not the hero.'))
    return '\n'.join(lines + [NEGATIVE]) + _cartoon_line(cartoon_only)


POSE_MIN_BORDER_KEYED = 0.90        # of the pixels on the picture's outer ring, the share the key must remove: less means the background is not the flat green
POSE_MIN_CLEAR, POSE_MIN_FIGURE = 0.05, 0.02       # of all the pixels: at least this much is background (cleared) and at least this much is the character (kept)
POSE_ASPECT_TOLERANCE = 0.15
POSE_RATIOS = {'1:1': 1.0, '2:3': 2 / 3, '3:4': 3 / 4, '4:5': 4 / 5, '9:16': 9 / 16, '3:2': 3 / 2, '4:3': 4 / 3, '5:4': 5 / 4, '16:9': 16 / 9}   # the ratios the Google connector accepts that fit a character
POSE_MAX_SIDE = 720                # the keyed picture is at most this tall (the same bound as the hero's keyOut)


def pose_ratio(reference: bytes) -> str:
    """The aspect ratio to ask a pose at: the supported one closest to the shape of its reference, so the pose comes back the hero's shape (key_pose refuses a pose of another shape)."""
    import io
    import math
    from PIL import Image
    w, h = Image.open(io.BytesIO(reference)).size
    best = min(POSE_RATIOS, key=lambda r: abs(math.log((w / h) / POSE_RATIOS[r])))
    off = abs((w / h) / POSE_RATIOS[best] - 1)
    if off > POSE_ASPECT_TOLERANCE:          # asked BEFORE any request: a shape Google cannot draw would be paid for and then refused by key_pose
        raise ArtError(f'the hero picture is {w}x{h}: no ratio Google draws is within {POSE_ASPECT_TOLERANCE:.0%} of its shape (nearest {best}, off by {off:.0%}), so no pose is asked')
    return best       # |pose width/height / hero width/height - 1|: a pose of another shape than its reference is not the same character at the same scale


def key_pose(data: bytes, reference: bytes) -> bytes:
    """The pose picture Google drew on flat green, as a transparent PNG: the same key as the hero's in the browser (studio.js keyOut: green dominance over the larger of red
    and blue, a soft edge, the green spill taken off the edge), run here so every refusal is a number the build report can carry. Raises ArtError (fail closed, the pose is
    drawn in code with the reason) when the picture is not the hero's shape, when its background was not the flat green (the ring of the picture is not cleared), when
    nothing was cleared or nothing was kept."""
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        im, ref = Image.open(io.BytesIO(data)), Image.open(io.BytesIO(reference))
        im.load()
        ref_w, ref_h = ref.size
    except (UnidentifiedImageError, OSError) as exc:
        raise ArtError(f'the pose or its reference is not an image: {exc}') from exc
    w, h = im.size
    shape = (w / h) / (ref_w / ref_h)
    if abs(shape - 1) > POSE_ASPECT_TOLERANCE:
        raise ArtError(f'the pose is {w}x{h} and its reference {ref_w}x{ref_h}: not the same shape (off by {abs(shape - 1):.0%}, at most {POSE_ASPECT_TOLERANCE:.0%})')
    if h > POSE_MAX_SIDE:
        im = im.resize((max(1, round(w * POSE_MAX_SIDE / h)), POSE_MAX_SIDE), Image.LANCZOS)
        w, h = im.size
    # the whole picture at once (numpy): a loop over the pixels took about 90% of the time of cutting a clip, and one video is keyed frame by frame. The rule per pixel is unchanged, to the
    # last bit: the alpha of each green dominance is taken from a table made with the same formula (test: tests/test_game_roster.py, every dominance and random pictures against the loop)
    import numpy as np
    rgb = np.frombuffer(im.convert('RGB').tobytes(), dtype=np.uint8).reshape(h, w, 3).astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    most = np.maximum(r, b)
    dom = g - most
    soft = np.array([round(255 * min(1.0, max(0.0, 1 - (d - 36) / 70))) for d in range(256)], dtype=np.int16)
    a = np.where((g > 90) & (dom > 36), soft[np.clip(dom, 0, 255)], 255)
    g = np.where(((a > 0) & (a < 255)) | (dom > 14), np.minimum(g, most + 8), g)
    cleared, kept = int((a == 0).sum()), int((a > 40).sum())
    ring = np.ones((h, w), dtype=bool)
    ring[2:h - 2, 2:w - 2] = False
    share = int((a[ring] == 0).sum()) / max(1, int(ring.sum()))
    if share < POSE_MIN_BORDER_KEYED:
        raise ArtError(f'the pose has no flat green background: only {share:.0%} of its outer ring was cleared by the key (at least {POSE_MIN_BORDER_KEYED:.0%})')
    if cleared / (w * h) < POSE_MIN_CLEAR or kept / (w * h) < POSE_MIN_FIGURE:
        raise ArtError(f'after the key the pose is {cleared / (w * h):.0%} clear and {kept / (w * h):.0%} character: not a character on a green ground')
    keyed = Image.frombytes('RGBA', (w, h), np.stack([r, g, b, a], axis=-1).astype(np.uint8).tobytes())
    buf = io.BytesIO()
    keyed.save(buf, format='PNG')
    return buf.getvalue()


# ---- the animation sheet (owner 2026-12-21, "real animation"; step 1, a sheet of frames from Google): ONE picture of a character in a 2x2 grid of four frames of one action, cut here
# into four pictures. Drawn on flat green with the character's picture as the reference (like a pose) and keyed per cell with key_pose. The numbers below are ESTIMATES, not measured
# on a real sheet: they are tuned after the first real sheet of the owner.
SHEET_GRID = (2, 2)                                   # columns, rows: the cells in reading order
SHEET_FRAMES = SHEET_GRID[0] * SHEET_GRID[1]
SHEET_RATIO = '1:1'                                   # what the request to Google carries (a strip of 4x1 is not a ratio the connector accepts)
SHEET_FOOT_TOLERANCE = 0.04                           # the feet (the bottom of the character) of the four cells may differ by this share of a cell's height
SHEET_MIN_FIGURE = 0.05                               # of a cell's pixels, the least the character keeps after the key
SHEET_EDGE = 1                                        # pixels from a cell's edge that the character must not reach
SHEET_ACTIONS = {                                     # the frames asked, in reading order: fixed here, not chosen by the model
    'walk': 'mid-stride with the left foot forward, the passing pose with the feet together, mid-stride with the right foot forward, the passing pose with the feet together',
    'action': 'the wind-up, the strike at its peak, the follow-through, back to the standing pose',
}
SHEET_MIN_DIFFERENCE = 0.01                           # the two frames that differ most must differ in this share of the box's pixels (their silhouettes): four copies of one picture are not an animation
SHEET_BASIS = 'estimate, not measured: tuned after the first real sheet'


def sheet_prompt(english: str, action: str, look: str | None = None) -> str:
    """The prompt of an animation sheet: the same character four times, in a 2x2 grid, one flat green ground. The attached image is the character."""
    if action not in SHEET_ACTIONS:
        raise ValueError(f'a sheet is one of {sorted(SHEET_ACTIONS)}, not {action!r}')
    return '\n'.join([
        style_anchor(english, look),
        'A character animation sheet for this game. The attached image is the character of this same game. Draw the SAME character (the same face, hair, outfit, colours, '
        'proportions, line and rendering) four times, in a 2 by 2 grid of four equal square cells, in reading order: ' + SHEET_ACTIONS[action] + '.',
        'Each cell holds ONE whole character, the same size in all four cells, facing right, with the feet on the same horizontal line at the bottom of its cell and an empty margin '
        'around it that touches no edge of the cell and no line between the cells. ' + _GREEN + '; no text, no numbers and no grid lines.',
        NO_GEAR,
        NEGATIVE])


def key_sheet(data: bytes) -> list[bytes]:
    """The four transparent PNGs of a sheet Google drew on flat green. Raises ArtError, naming the cell, when the picture is not an image or not square enough for the grid, when a cell
    has no flat green ground or is empty (key_pose), when the character touches the edge of its cell (a frame cut off), or when the feet of the four cells are not on one line (within
    SHEET_FOOT_TOLERANCE of a cell's height). One failing cell fails the whole sheet: the build never draws a frame in code and never swaps in another picture."""
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        sheet = Image.open(io.BytesIO(data))
        sheet.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ArtError(f'the sheet is not an image: {exc}') from exc
    cols, rows = SHEET_GRID
    w, h = sheet.size
    if abs((w / h) - 1) > POSE_ASPECT_TOLERANCE:
        raise ArtError(f'the sheet is {w}x{h}: not the square it was asked at (off by {abs(w / h - 1):.0%}, at most {POSE_ASPECT_TOLERANCE:.0%})')
    cw, ch = w // cols, h // rows
    frames, feet = [], []
    for i in range(cols * rows):
        x, y = (i % cols) * cw, (i // cols) * ch
        buf = io.BytesIO()
        sheet.crop((x, y, x + cw, y + ch)).convert('RGB').save(buf, format='PNG')
        cell = buf.getvalue()
        try:
            keyed = key_pose(cell, cell)
        except ArtError as exc:
            raise ArtError(f'sheet cell {i + 1} of {cols * rows}: {exc}') from exc
        im = Image.open(io.BytesIO(keyed))
        alpha = im.getchannel('A').point(lambda a: 255 if a > 40 else 0)
        box = alpha.getbbox()
        if box is None or alpha.histogram()[255] / (im.width * im.height) < SHEET_MIN_FIGURE:
            raise ArtError(f'sheet cell {i + 1} of {cols * rows} is empty: less than {SHEET_MIN_FIGURE:.0%} of it is the character')
        if box[0] <= SHEET_EDGE or box[1] <= SHEET_EDGE or box[2] >= im.width - SHEET_EDGE or box[3] >= im.height - SHEET_EDGE:
            raise ArtError(f'sheet cell {i + 1} of {cols * rows}: the character touches the edge of its cell (box {box} of {im.width}x{im.height}): a frame cut off')
        frames.append((im, box))
        feet.append(box[3] / im.height)
    if max(feet) - min(feet) > SHEET_FOOT_TOLERANCE:
        raise ArtError(f'the feet of the {len(feet)} frames are not on one line: they differ by {max(feet) - min(feet):.1%} of a cell, at most {SHEET_FOOT_TOLERANCE:.0%} ({SHEET_BASIS})')
    # every frame is cut to the SAME box (the union of the four characters): the cell's empty margin goes, the frames keep their place against each other (the feet stay on one line)
    # and the picture is as tight as its frames: NOT as tight as the idle sprite (which keeps the margin Google drew), so studio.js measures the figure of each picture in the browser and draws
    # the body of every state at one size with its feet on one line (g.drawSprite's height h is the height of the standing figure)
    ux0, uy0 = min(b[0] for _, b in frames), min(b[1] for _, b in frames)
    ux1, uy1 = max(b[2] for _, b in frames), max(b[3] for _, b in frames)
    out = []
    for im, _ in frames:
        buf = io.BytesIO()
        im.crop((ux0, uy0, ux1, uy1)).save(buf, format='PNG')
        out.append(buf.getvalue())
    # four copies of one picture pass every check above and would be paid for, shown as 'animated' and not move: the two frames that differ most must differ (silhouette)
    from PIL import ImageChops
    masks = [im.crop((ux0, uy0, ux1, uy1)).getchannel('A').point(lambda a: 255 if a > 40 else 0) for im, _ in frames]
    area = masks[0].width * masks[0].height
    most = max(ImageChops.difference(a, b).histogram()[255] / area for i, a in enumerate(masks) for b in masks[i + 1:])
    if most < SHEET_MIN_DIFFERENCE:
        raise ArtError(f'the {len(masks)} frames are the same picture: the two that differ most differ in {most:.2%} of the box, at least {SHEET_MIN_DIFFERENCE:.0%} ({SHEET_BASIS})')
    return out


# What the planner keeps first when the game's own plan names more pictures than MAX_IMAGES allows (owner 2026-12-21): the hero, the STAGES backgrounds, then enemies, bosses, items,
# then the objects of the world, and only what is left goes to the hero's poses, at least MIN_POSES of them. The rest is DROPPED and reported, never drawn in code.
PLAN_ORDER = ('hero', 'enemy', 'boss', 'collectible', 'powerup', 'obstacle', 'prop', 'npc', 'projectile')
MIN_POSES = 2
MAX_PLANNED = 3 * MAX_IMAGES        # a plan longer than this is not a plan: refused, as before, with the problem named


def prioritise(sprites: list[dict], *, stages: int = STAGES, hero_given: bool = False, used: int | None = None) -> tuple[list[dict], list[dict]]:
    """(kept, dropped) for the game's named sprites. The budget is MAX_IMAGES minus the stage backgrounds minus the cartoon hero of the customer's photo (`hero_given`).
    World sprites keep the order PLAN_ORDER (then the order the game named them), poses keep walk-a, walk-b, jump, action. At least MIN_POSES poses (when named) are kept
    before the world takes the rest. `dropped` rows are {'role', 'kind', 'reason'}: the report and the manifest say them, the game's code must not draw them."""
    budget = MAX_IMAGES - stages - (1 if hero_given else 0)
    if used is not None:        # a later round: `used` pictures (backgrounds, the hero, every sprite already asked) hold their slots for good; the room is what is left
        budget = MAX_IMAGES - used
    heroes = [x for x in sprites if x['kind'] == 'hero']
    poses = sorted((x for x in sprites if x['kind'] == 'pose'), key=lambda x: next((i for i, suf in enumerate(POSE_SUFFIXES) if x['role'].endswith('-' + suf)), 99))
    world = sorted((x for x in sprites if x['kind'] not in ('hero', 'pose')), key=lambda x: PLAN_ORDER.index(x['kind']))
    left = max(0, budget - len(heroes))
    reserve = min(len(poses), MIN_POSES, left)
    kept_world = world[:max(0, left - reserve)]
    kept_poses = poses[:min(len(poses), max(reserve, left - len(kept_world)))]
    keep = {x['role'] for x in heroes + kept_world + kept_poses}
    dropped = [{'role': x['role'], 'kind': x['kind'],
                'reason': f'dropped by the planner: the game named more pictures than the {MAX_IMAGES} per game allow (the hero, {stages} backgrounds, then enemies, bosses, items, objects, then poses): not asked, not drawn in code'}
               for x in sprites if x['role'] not in keep]
    return [x for x in sprites if x['role'] in keep], dropped


def parse_sprites(raw, heroes=(), *, plan: bool = False) -> tuple[list[dict], list[str]]:
    """The `sprites` the game model named in its answer, as [{'role', 'kind', 'look'}], and the problems. A look over MAX_LOOK_CHARS is cut at a word; nothing else is
    repaired here (fit_answer repairs the form of an answer before this reads it). Absent or null: no sprites.
    More than MAX_IMAGES is a problem: the game must fit the owner's cap of pictures."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ['sprites must be a list of {"role", "kind", "look"}']
    out, problems, seen = [], [], set()
    # a pose belongs to a hero: its role is <a hero role>-<suffix>. The hero roles are the kind 'hero' sprites of this answer and `heroes` (decided in an earlier round);
    # with none at all the hero is the cartoon of the customer's photo (g.hero()), whose role name is 'hero'
    hero_roles = {x.get('role') for x in raw if isinstance(x, dict) and x.get('kind') == 'hero'} | set(heroes) or {'hero'}
    limit = MAX_PLANNED if plan else MAX_IMAGES            # plan=True: a plan over MAX_IMAGES is cut by prioritise(), not sent back to the model
    if len(raw) > limit:
        problems.append(f'sprites names {len(raw)} pictures; at most {limit} per game' + ('' if plan else ', the hero and the stage backgrounds included'))
    if sum(1 for x in raw if isinstance(x, dict) and x.get('kind') == 'pose') > MAX_POSES:
        problems.append(f'sprites names more than {MAX_POSES} poses of the hero; at most {MAX_POSES} (roles <hero>-{" / <hero>-".join(POSE_SUFFIXES)})')
    for i, item in enumerate(raw[:limit + 1]):
        if not isinstance(item, dict):
            problems.append(f'sprites[{i}] must be an object {{"role", "kind", "look"}}')
            continue
        role, kind, look = item.get('role'), item.get('kind'), item.get('look')
        if not isinstance(role, str) or len(role) > MAX_ROLE_CHARS or not ROLE_RE.fullmatch(role):
            problems.append(f'sprites[{i}].role must be lowercase letters and digits joined by single hyphens, at most {MAX_ROLE_CHARS} characters, not {str(role)[:40]!r}')
            continue
        if role in seen:
            problems.append(f'sprites names the role {role!r} twice')
            continue
        if kind not in SPRITE_KINDS:
            problems.append(f'sprites[{i}].kind must be one of {list(SPRITE_KINDS)}, not {str(kind)[:40]!r}')
            continue
        if kind == 'pose' and not any(role == f'{h}-{x}' for h in hero_roles for x in POSE_SUFFIXES):
            problems.append(f'sprites[{i}] is a pose: its role must be <hero role>-<one of {list(POSE_SUFFIXES)}> with the hero role one of {sorted(hero_roles)}, not {role!r}')
            continue
        if isinstance(look, str):
            look = at_word(look.strip(), MAX_LOOK_CHARS)
        if not isinstance(look, str) or not 3 <= len(look) <= MAX_LOOK_CHARS:
            problems.append(f'sprites[{i}].look must be text of 3 to {MAX_LOOK_CHARS} characters (what the picture shows)')
            continue
        seen.add(role)
        out.append({'role': role, 'kind': kind, 'look': look.strip()})
    return out, problems


MAX_TITLE_CHARS = 60


def at_word(text: str, limit: int) -> str:
    """`text` as it is when it fits `limit` characters, else its beginning up to the last whole word that does."""
    if len(text) <= limit:
        return text
    head = text[:limit + 1]
    cut = head.rsplit(None, 1)[0] if len(head.split()) > 1 else text[:limit]
    return cut[:limit].rstrip(' ,;:-')


def _short_role(role: str, limit: int) -> str:
    """A role of at most `limit` characters made from `role` alone, so every round of the build makes the same one (its picture is bought once)."""
    if len(role) <= limit:
        return role
    return role[:limit - 5].rstrip('-') + '-' + hashlib.sha256(role.encode()).hexdigest()[:4]


def _quoted(names) -> re.Pattern:
    return re.compile(r"""(['"`])(""" + '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r""")\1""")


def _renamed(code: str, names: dict, roles: set, *, drawn: bool) -> str | None:
    """`code` with every whole quoted string that is a key of `names` changed to its value, or None when that is not safe: an old name is left somewhere else (part of a
    longer string, built from parts, a comment), or `drawn` and no whole string names it at all (the code may build the name, which cannot be followed)."""
    new, count = _quoted(names).subn(lambda m: m[1] + names[m[2]] + m[1], code)
    rest = _quoted(set(roles) | set(names.values())).sub('', new)
    if (drawn and not count) or any(old in rest for old in names):
        return None
    return new


def fit_answer(data, *, art: bool, heroes=(), known=(), photo_hero: bool = False):
    """The model's answer with the faults of FORM repaired where the meaning is clear, so it does not send the whole game back to the code model (the owner 2026-12-23):
    a title over MAX_TITLE_CHARS is cut at a word; with an art plan, a pose outside the series (or past MAX_POSES) is dropped and the code draws the standing figure in
    its place, and a role over MAX_ROLE_CHARS is shortened in the list and in the code together. What cannot be done safely is left for the parser to refuse, as before.
    `heroes` / `known`: the hero roles and the roles this build already decided (never renamed)."""
    if not isinstance(data, dict):
        return data
    out, log = dict(data), logging.getLogger(__name__)
    title = out.get('title')
    if isinstance(title, str) and len(title.strip()) > MAX_TITLE_CHARS:
        out['title'] = at_word(title.strip(), MAX_TITLE_CHARS)
        log.warning('GAME_ANSWER_FITTED title of %s characters cut to %s', len(title.strip()), len(out['title']))
    raw, code = out.get('sprites'), out.get('code')
    if art and photo_hero and isinstance(raw, list):          # the photo hero's own entry only declares its moves: it is not a picture to draw
        mine = [x for x in raw if isinstance(x, dict) and x.get('role') == 'hero' and x.get('human') is True and not x.get('kind') and not x.get('look')]
        if mine:
            raw = out['sprites'] = [x for x in raw if x not in mine]
            out['photo_hero'] = mine[0]
    if not art or not isinstance(raw, list) or len(raw) > MAX_PLANNED or not isinstance(code, str):
        return out
    items = [dict(x) if isinstance(x, dict) and isinstance(x.get('role'), str) and ROLE_RE.fullmatch(x['role']) else x for x in raw]
    valid = lambda x: isinstance(x, dict) and isinstance(x.get('role'), str) and ROLE_RE.fullmatch(x['role']) is not None
    figures = {x['role'] for x in items if valid(x) and x.get('kind') == 'hero'} | set(heroes) | ({'hero'} if photo_hero else set())
    roles = {x['role'] for x in items if valid(x)}

    def base_of(role):          # the hero a pose role belongs to, the longest that fits
        return max((h for h in figures if role.startswith(h + '-')), key=len, default=None)

    poses, kept = 0, []
    for x in items:
        base = base_of(x['role']) if valid(x) and x.get('kind') == 'pose' else None
        if base is None:
            kept.append(x)
            continue
        inside = x['role'][len(base) + 1:] in POSE_SUFFIXES
        if inside and poses < MAX_POSES:
            poses += 1
            kept.append(x)
            continue
        fixed = _renamed(code, {x['role']: base}, roles, drawn=False)
        if fixed is None:
            kept.append(x)
            continue
        code = fixed
        log.warning('GAME_ANSWER_FITTED pose %r dropped (%s): the standing figure %r is drawn', x['role'], f'more than {MAX_POSES} poses' if inside else 'not of the pose series', base)
    items = kept

    longest = max(len(s) for s in POSE_SUFFIXES) + 1
    taken = {x['role'] for x in items if valid(x)} | set(known)
    groups = []
    for x in items:
        if not valid(x) or x.get('kind') not in SPRITE_KINDS or x['role'] in known:
            continue
        role = x['role']
        if x['kind'] == 'hero':
            mine = [y['role'] for y in items if valid(y) and y.get('kind') == 'pose' and base_of(y['role']) == role]
            if len(role) <= MAX_ROLE_CHARS and all(len(r) <= MAX_ROLE_CHARS for r in mine):
                continue
            short = _short_role(role, MAX_ROLE_CHARS - longest)
            groups.append({role: short, **{r: short + r[len(role):] for r in mine if r[len(role) + 1:] in POSE_SUFFIXES}})
        elif x['kind'] != 'pose' and len(role) > MAX_ROLE_CHARS:
            groups.append({role: _short_role(role, MAX_ROLE_CHARS)})
    for names in groups:
        names = {old: new for old, new in names.items() if old != new}
        if not names or set(names.values()) & taken:
            continue
        fixed = _renamed(code, names, taken, drawn=True)
        if fixed is None:
            continue
        code = fixed
        taken |= set(names.values())
        for y in items:
            if valid(y) and y['role'] in names:
                y['role'] = names[y['role']]
        log.warning('GAME_ANSWER_FITTED roles shortened to %s characters: %s', MAX_ROLE_CHARS, names)
    out['sprites'], out['code'] = items, code
    return out


SPRITE_CALL = re.compile(r"""(?:\b(?:sprite|drawSprite)\s*\(\s*(?:[A-Za-z_$][\w$]*\s*,\s*)?|\bStudio\s*\.\s*actor\s*\(\s*[\w$.]+\s*,\s*)['"]([^'"]*)['"]""")


def sprite_roles_in(code: str) -> set:
    """The roles the game's code names literally in g.sprite('role'), g.drawSprite(c, 'role', ...) or Studio.actor(g, 'role', ...)."""
    return set(SPRITE_CALL.findall(code or ''))


@dataclass
class ArtResult:
    files: dict = field(default_factory=dict)        # repository path -> (bytes, mime)
    hero: str | None = None
    stages: list = field(default_factory=list)
    report: dict = field(default_factory=dict)
    sprites: dict = field(default_factory=dict)      # role -> repository path of a generated sprite (only the roles Google drew)
    sheets: dict = field(default_factory=dict)       # role -> {action: [four repository paths]} of an animation sheet (only the sheets that passed key_sheet)
    motions: dict = field(default_factory=dict)      # role -> {motion: {path, frames, fw, fh, fps, loop}}: the strips cut from Google's videos (game_motion; only with OMNI_GAME_VIDEO=on)
    live: dict = field(default_factory=dict)         # stage index -> path of the MP4 loop of that stage's background (game_motion)
    video_done: set = field(default_factory=set)     # (role, motion) and ('stage', n) already asked in this build (game_motion): never asked again
    video_rate_waited: float = 0.0                   # seconds waited on a video rate limit that has not lifted (game_motion.RATE_BUDGET_S)
    video_seconds: float = 0.0                       # the video time this build has used, over all its rounds (game_motion.draw_videos' budget_s is for all of them)
    decided: set = field(default_factory=set)        # every sprite role already decided in this build (drawn or fallen back): never asked again
    roster: bool = False                             # a fighting game with a roster (game_roster): its fighters are of kind 'hero' beside the cartoon of the customer's photo
    look: str | None = None                          # the look of every picture of this game (game_look), None: STYLE
    ui: dict = field(default_factory=dict)           # part -> {path, w, h, window, r}: the frames of the score and of a health bar (game_parts); empty while there is no shared set
    english: str = ''                                # the game's description in English, translated once
    extra: int = 0                                   # pictures of this game made outside the journal (the hero approved in the preview): they count too
    char_room: int | None = None                     # the characters of the game's files that may hold art (builder._picture_room); None: not counted (the preview's one picture)
    booked: dict = field(default_factory=dict)       # key role -> the characters held for a picture that is asked and not yet in `files`
    local: set = field(default_factory=set)          # roles whose request may have left in THIS process: the count when the provider keeps no journal
    pending: set = field(default_factory=set)        # roles holding a slot right now (asked, not settled): parallel requests never overrun the cap
    spend: dict = field(default_factory=lambda: {'quoted': Decimal('0')})
    lock: object = field(default_factory=threading.Lock, repr=False, compare=False)


def _fit(data: bytes, mime: str, *, label: str) -> tuple[bytes, str]:
    """The picture as the page carries it: at most MAX_IMAGE_BYTES, no metadata (web_rendition re-encodes, as for every image of the platform)."""
    from .web_rendition import rendition
    r = rendition(data, mime, place='products', max_bytes=MAX_IMAGE_BYTES, label=label)
    if r.get('over_budget'):
        raise ArtError(f'{label} is {r["bytes"]} bytes after fitting; at most {MAX_IMAGE_BYTES}')
    return r['data'], r['mime']


def _fit_png(data: bytes, label: str, *, sides=(768, 640, 512, 384), max_bytes: int = MAX_IMAGE_BYTES) -> tuple[bytes, str]:
    """The keyed hero (and every sprite) as the page carries it: LOSSLESS PNG (a lossy WebP smears the green key into the figure's edge, and a sprite keeps its
    alpha), at most `max_bytes`, by stepping the long side down `sides` until it fits; none fits: ArtError."""
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            base = im.convert('RGBA' if 'A' in im.getbands() else 'RGB')
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ArtError(f'{label} is not an image: {type(exc).__name__}') from exc
    for side in sides:
        im = base.copy()
        im.thumbnail((side, side))
        out = io.BytesIO()
        im.save(out, format='PNG', optimize=True)
        if out.tell() <= max_bytes:
            return out.getvalue(), 'image/png'
    raise ArtError(f'{label} does not fit {max_bytes} bytes as a lossless PNG even at {sides[-1]} px')


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


_NO_LOCK = _NoLock()


def art_prefix(build_id: str) -> str:
    """The idempotency keys of one build's generated art all start with this; the journal's child keys add ':<index>'."""
    return f'{build_id}:game-free-art:'


# The only failures worth one more try: the provider ANSWERED and said it drew nothing. An outcome that is unknown (the request may have left and been paid for: the journal refuses a
# second send, AmbiguousSubmission) and a refusal before any request (no price, a cap) would only repeat, so they are not retried; they stop the build loudly like any other failure.
RETRYABLE = ('the image provider ended ', 'the image provider returned no picture')
# What Google says when it DEFINITELY drew nothing and charged nothing (providers/google_image.py: GoogleImageRefused(definite=True) closes the journal entry, so the same key may be sent
# again): a 4xx and a "returned no image" (NO_IMAGE, a safety block). submit raises it as a CapabilityProviderFailure. The unknown outcomes are CapabilityOutcomeUnknown (a subclass: never
# retried) and a picture that is not transparent (GoogleImageNotTransparent: the image was made and may have been charged, its journal entry stays open, never asked again).
GOOGLE_DEFINITE = ('Google refused the image request', 'Google returned no image')


def _retry_worthwhile(exc: Exception) -> bool:
    from .capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
    if isinstance(exc, ArtError):
        return str(exc).startswith(RETRYABLE)           # a poll that ended FAILED or a task with no picture (a connector that polls: the same task again may not draw anew)
    return isinstance(exc, CapabilityProviderFailure) and not isinstance(exc, CapabilityOutcomeUnknown) and str(exc).startswith(GOOGLE_DEFINITE)


# The owner 2026-12-23: a passing fault of Google must not stop a paid game. Every way of asking again is counted and bounded:
#   - "drew nothing, charged nothing" (above): once more under the same key;
#   - a 429 that outlasted the connector's own backoff (nothing was created, its journal entry is closed): the waits of RATE_LIMIT_WAITS_S, then the same key again;
#   - a 5xx, a timeout or a broken connection (the request may have been charged), or a picture that is not transparent (it was made): ONE more request under a NEW
#     key (NEW_KEY), as a continued build does (image_provider.ContinuedJournal). The first stays in the journal and in the quoted total; the new one takes its own
#     slot of MAX_IMAGES and passes the same money caps.
NEW_KEY = '~2'
RATE_LIMIT_WAITS_S = (30.0, 90.0)
UNKNOWN_PAUSE_S = 5.0
UNKNOWN_TRANSIENT = ('Google image request did not complete', 'Google image request failed (HTTP 5', 'Google image request failed (HTTP 408', 'Google image request failed (HTTP 425')
NOT_TRANSPARENT = 'Google answered a transparent request'


def _new_key_worthwhile(exc: Exception) -> bool:
    from .capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
    if isinstance(exc, CapabilityOutcomeUnknown):
        return str(exc).startswith(UNKNOWN_TRANSIENT)
    return isinstance(exc, CapabilityProviderFailure) and str(exc).startswith(NOT_TRANSPARENT)


def _ask_retry(provider, *, art=None, deadline: float | None = None, new_key: bool = True, patient: bool = True, **kw) -> tuple[bytes, str]:
    """_ask, asked again when the fault is one that passes (the rules above). At most one extra try under the same key, len(RATE_LIMIT_WAITS_S) waits and ONE new key,
    so the loop ends. `new_key` False: a request whose outcome is unknown is never sent twice (the customer's own photo: the recorded consent says once a build; an
    animation sheet: the build goes on without it). `patient` False (a web request that answers a waiting customer: the hero preview): no wait after a 429 and no new key. `art`: the slot of the new key is taken in it. `deadline` (time.monotonic): no wait that would pass it."""
    from .providers.image_provider import ProviderRateLimited
    role, build_id = kw.get('role'), kw.get('build_id')
    sleep = getattr(provider, 'sleep', None) or time.sleep
    waits, same_used, first, key_role, taken = list(RATE_LIMIT_WAITS_S) if patient else [], False, None, None, None
    log = logging.getLogger(__name__)
    try:
        while True:
            try:
                return _ask(provider, **kw, **({'key_role': key_role} if key_role else {}))
            except ProviderRateLimited as exc:
                if not waits or (deadline is not None and time.monotonic() + waits[0] >= deadline):
                    raise
                wait_s = waits.pop(0)
                log.warning('GAME_ART_ASKED_AGAIN build=%s role=%s: rate limited, nothing was created: waiting %g s (%s)', build_id, role, wait_s, str(exc)[:160])
                sleep(wait_s)
            except Exception as exc:                              # noqa: BLE001
                if not same_used and _retry_worthwhile(exc):
                    same_used, first = True, first or exc
                    log.warning('GAME_ART_ASKED_AGAIN build=%s role=%s: nothing was made, same key: %s', build_id, role, str(exc)[:160])
                    continue
                if patient and new_key and key_role is None and _new_key_worthwhile(exc) and (art is None or _take_slot(art, provider, build_id, role + NEW_KEY)):
                    first, key_role = first or exc, role + NEW_KEY
                    taken = key_role if art is not None else None
                    log.warning('GAME_ART_ASKED_AGAIN build=%s role=%s: one more request under a new key, the first stays counted: %s', build_id, role, str(exc)[:160])
                    sleep(UNKNOWN_PAUSE_S)
                    continue
                if first is None:
                    raise
                raise ArtError(f'{type(exc).__name__}: {str(exc)[:160]} (after one retry; the first try: {str(first)[:100]})') from exc
    finally:
        if taken:
            _settle_slot(art, taken, kw.get('note') or {})


def build_cap(provider) -> Decimal:
    """The money cap of the pictures of one build: MAX_BUILD_USD, or, when the build also buys video, the one cap of both, which is kept in its journal
    (the owner 2026-12-22, game_video.MAX_BUILD_USD; the durable count is BuildBudgetJournal's)."""
    from .providers.image_provider import BuildBudgetJournal
    journal = getattr(provider, 'journal', None)
    return journal.cap_usd if isinstance(journal, BuildBudgetJournal) else MAX_BUILD_USD


def _ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, photo=None, consent=None, note: dict, spend: dict,
         shows_person: bool = True, transparent: bool = False, lock=None, key_role: str | None = None) -> tuple[bytes, str]:
    from .capabilities import CapabilityRequirement
    stored = getattr(provider, 'stored', None)
    handle = None
    for name in ((key_role,) if key_role else (role, role + NEW_KEY)):          # an earlier attempt may have the picture under the new key of an ask-again
        handle = handle or (stored(art_prefix(build_id) + name) if callable(stored) else None)
    if handle is not None:
        # the review of #842 (S2): an earlier attempt of this build already paid for this role. Its picture is used as it is, whatever request
        # made it (a new translation or look would make submit refuse the key): nothing is sent, nothing is quoted again, the report says so
        note['stored'] = True
        without = getattr(provider, 'drawn_without_person', None)          # the request that made it may not be the one of now: what it sent is read from its own record
        note['without_person'] = bool(callable(without) and without(handle))
        return _collect(provider, handle, role)
    constraints = {'prompt': prompt, 'aspect_ratio': ratio}
    if transparent:
        constraints['background'] = 'transparent'               # the transparent model (game_kit.art's road): refused before any call when none is configured
    if photo is not None:
        # main's reference-image path (#751: one image, REFERENCE_MODELS, hashed into the idempotency key) plus the person gate of the connector
        constraints['reference_image'] = {'mime': photo[1], 'data': base64.b64encode(photo[0]).decode('ascii')}
        if shows_person:
            constraints['reference_shows_person'] = True
            constraints['reference_consent'] = consent
    req = CapabilityRequirement(id=f'game-free-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False, constraints=constraints)
    quote = provider.quote(req)                                  # read before the call, and the call is refused when it is unpriced or over a cap
    from .provider_contracts import unpriced as is_unpriced
    if is_unpriced(quote.pricing_version):
        note['quote'] = 'unknown'
        raise ArtError(f'{role} refused before any request: the provider quote carries no price (no spend without a number)')
    try:
        price = Decimal(str(quote.maximum_cost_usd))
    except ArithmeticError as exc:                               # decimal.InvalidOperation is one
        note['quote'] = 'unreadable'
        raise ArtError(f'{role} refused before any request: the provider quote {str(quote.maximum_cost_usd)[:40]!r} is not a number') from exc
    if not price.is_finite() or price < 0:
        note['quote'] = 'unreadable'
        raise ArtError(f'{role} refused before any request: the provider quote {price} is not a finite number of at least 0')
    note['quote'] = str(price)
    if price > MAX_IMAGE_USD:
        raise ArtError(f'{role} refused before any request: its quote {price} USD is over the {MAX_IMAGE_USD} USD cap of one picture')
    with (lock or _NO_LOCK):                                       # parallel sprites: the check and the sum are one step
        if spend['quoted'] + price > (cap := build_cap(provider)):
            raise ArtError(f'{role} refused before any request: {spend["quoted"]} USD quoted so far plus {price} is over the {cap} USD cap of the art of one build')
        spend['quoted'] += price
    note['requested'] = True                                     # from here the request may reach the provider: it counts against MAX_IMAGES
    if photo is not None:
        note['photo_request_made'] = True                        # from here the picture may have left the platform, whatever happens next
    from .providers.image_provider import ProviderRateLimited
    try:
        handle = provider.submit(req, idempotency_key=art_prefix(build_id) + (key_role or role))
    except ProviderRateLimited:                                  # refused before anything was made (the connector closed its journal entry): nothing is held for it
        with (lock or _NO_LOCK):
            spend['quoted'] -= price
        raise
    return _collect(provider, handle, role)


def _collect(provider, handle, role: str) -> tuple[bytes, str]:
    state = provider.poll(handle)
    if state.status != 'SUCCEEDED':
        raise ArtError(f'the image provider ended {role} as {state.status}')
    result = provider.collect(handle)
    if not result.payloads or not result.payloads[0].data:
        raise ArtError(f'the image provider returned no picture for {role}')
    p = result.payloads[0]
    if p.mime_type not in EXT:
        raise ArtError(f'{role}: a picture of type {p.mime_type!r} cannot be carried')
    return bytes(p.data), p.mime_type


def strip_photo(data: bytes, mime: str) -> tuple[bytes, str]:
    """The customer's photo as it is sent: decoded and re-encoded as PNG, so EXIF (GPS, device, time) and any other metadata is gone, at most
    MAX_PHOTO_SIDE pixels on the long side. A file that is not an image raises ArtError: nothing is sent."""
    import io
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)          # a phone photo says how it is turned in a tag that the re-encoding drops: turn the pixels first
            im = im.convert('RGBA' if 'A' in im.getbands() else 'RGB')
            im.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
            out = io.BytesIO()
            im.save(out, format='PNG')
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ArtError(f'the photo is not an image that can be sent: {type(exc).__name__}') from exc
    return out.getvalue(), 'image/png'


MAX_DESCRIPTION_CHARS = 900       # what the translation is asked for: the English line is bounded (image_prompt.MAX_CHARS), so is its source


def art_description(request: str, *, limit: int = MAX_DESCRIPTION_CHARS) -> str:
    """What the game's art is made from: the game's name and play line and the customer's answer about the picture FIRST,
    then the request as it came, the whole bounded to `limit` characters at a word. A long brief (the owner's run past 1,700
    characters) put the subject at the end of the text and a bound cut it off; now the subject is what the bound keeps. A
    request with neither is returned unchanged."""
    from .capability_planner import game_subject, recorded_picture_answer
    head = [part for part in (game_subject(request), recorded_picture_answer(request)) if part]
    if not head:
        return request
    text = ' | '.join(dict.fromkeys(head)) + '\n\n' + request
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0]


GAME_ENGLISH_CHARS = 1500        # the English line of a game: a whole brief fits (the 400 of a web picture stopped the owner's game, 2026-12-23)


def game_english(description: str, *, translate) -> str:
    """The game's English line, which opens every request for a picture or a clip. A long brief is shortened, never a reason to stop the build.
    An answer that cannot be used (a Hebrew word left in it, or nothing said) is asked for once more; then the words that are not English
    are taken out of it, and only an answer that still describes no picture stops the build. A first ask the model did not answer at all is raised as
    it is: the router has already tried its other models. When the SECOND ask fails (an outage, the build's budget, nothing said), the words that are not
    English are taken out of the first answer instead. A stop or a deadline of the build is never answered by a fallback: it goes up."""
    from .image_prompt import ImagePromptError, without_foreign_words
    from .model_policy import ModelPolicyViolation
    said: list[str] = []

    def heard(text: str) -> str:
        said.append(translate(text))
        return said[-1]

    def line(how) -> str:
        return english_for({'subject': description}, translate=how, store=None, key='', room=GAME_ENGLISH_CHARS)
    for attempt in (1, 2):
        try:
            return line(heard)
        except (ImagePromptError, ModelPolicyViolation) as exc:
            if not said:
                raise
            logging.getLogger(__name__).warning('GAME_ENGLISH_ANSWER_UNUSABLE attempt=%d: %s', attempt, exc)
            failed = exc
            if getattr(exc, 'translation_failed', False) or isinstance(exc, ModelPolicyViolation):
                break
    for answer in reversed(said):
        try:
            return line(lambda _: without_foreign_words(answer))
        except ImagePromptError as exc:
            logging.getLogger(__name__).warning('GAME_ENGLISH_NOTHING_LEFT: %s', exc)
    raise failed


def generate(provider, *, build_id: str, description: str, translate, photo=None, consent=None, stages: int = STAGES, photo_note: str | None = None,
             line=None,
             ready_hero: tuple | None = None, look: str | None = None, look_note: str | None = None, char_room: int | None = None, patient: bool = True,
             into: ArtResult | None = None) -> ArtResult:
    """The hero (only with a photo AND a consent) and `stages` backgrounds. `photo` is (bytes, mime). Any provider failure for the hero or a
    background is recorded in the report under `failed` with its reason and the picture is absent: nothing replaces it. A privacy refusal is
    not a failure: the photo is not sent, and the report says so."""
    if not 0 <= stages <= STAGES:
        raise ValueError(f'stages is 0 to {STAGES}')
    if into is not None:                                # backgrounds added to a game whose hero was made before (add_stages)
        english = into.english
    else:
        english = game_english(description, translate=translate)
        english = english if line is None else line(english)
    out = into if into is not None else ArtResult(english=english, look=look, char_room=char_room)
    rep = out.report = into.report if into is not None else {'provider': getattr(provider, 'name', type(provider).__name__), 'images': [], 'failed': [], 'roles': [],
                        'cap': {'max_images': MAX_IMAGES, 'counted': 0},
                        'photo': {'given': photo is not None, 'sent': False, 'sha256': None, 'consent': None, 'reason': None}}
    from .game_look import for_a_person, of_a_photo
    hero_look, photo_look_note = of_a_photo(look)              # a real person is drawn only in a look the recorded consent covers
    if look is not None or look_note:
        rep['look'] = {'look': look, 'note': '; '.join(n for n in (look_note, photo_look_note if photo is not None or ready_hero is not None else None) if n) or None}
    if photo is None and photo_note:
        rep['photo']['reason'] = photo_note
    if photo is not None and photo_note:
        rep['photo']['note'] = photo_note        # a default taken for the photo (the only picture is the person): said in the report, not silent
    if photo is not None:
        photo = strip_photo(*photo)          # metadata (EXIF/GPS) never leaves; what is sent, and recorded, is this re-encoded picture
        rep['photo']['sha256'] = hashlib.sha256(photo[0]).hexdigest()
        if not (consent or '').strip():
            rep['photo']['reason'] = 'no consent recorded: the photo was not sent to the provider and no hero was generated'
        else:
            rep['photo']['consent'] = consent
    spend = out.spend
    jobs = []
    if ready_hero is not None:
        # the owner approved this very picture in the preview: it is the hero, nothing is sent again (the report says so, and it carries no quote)
        data, mime = ready_hero
        if mime not in EXT:
            raise ArtError(f'the approved hero is of type {mime!r}, which cannot be carried')
        path = HERO_PATH.format(n='1', ext=EXT[mime])
        out.files[path], out.hero = (bytes(data), mime), path
        rep['images'].append({'role': 'hero', 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'source': 'approved-preview'})
        out.extra += 1                                       # a generated picture of this game (made in the preview): it counts against MAX_IMAGES
        _role(out, 'hero', 'hero', source=_source(provider), path=path, note='approved in the preview: not asked again, no quote')
        if photo is not None:
            rep['photo']['reason'] = 'the hero is the picture the owner approved in the preview: the photo was not sent again'
    cartoon_only, (about,) = for_a_person(look, english)          # the description may not bring in the look that was refused for the photo
    if photo is not None and (consent or '').strip():
        jobs.append(('hero', 'game hero character', hero_prompt(about, hero_look, cartoon_only=cartoon_only), '3:4', photo))
    if ready_hero is not None:
        jobs = [j for j in jobs if j[0] != 'hero']          # the approved picture is the hero: nothing is asked for it
    for n in range(1, stages + 1):
        jobs.append((f'stage-{n}', 'game stage background', stage_prompt(english, n, stages, look), STAGE_RATIO, None))
    for role, purpose, prompt, ratio, ph in jobs:
        note = {'role': role}
        kind = 'hero' if role == 'hero' else 'background'
        if not _book_room(out, provider, build_id, role, chars_of(MAX_IMAGE_BYTES)):
            why = _size_cut(out, role, kind)
            rep['failed'].append({'role': role, 'reason': why})
            _role(out, role, kind, reason=why)
            continue
        if not _take_slot(out, provider, build_id, role):
            why = f'over the cap of {MAX_IMAGES} generated pictures per game: not asked'
            rep['failed'].append({'role': role, 'reason': why})
            _role(out, role, kind, reason=why)
            continue
        try:
            try:
                data, mime = _ask_retry(provider, art=out, new_key=ph is None, patient=patient, build_id=build_id, role=role, purpose=purpose, prompt=prompt, ratio=ratio, photo=ph,
                                  consent=consent, note=note, spend=spend, lock=out.lock)
            finally:
                _settle_slot(out, role, note)
            if ph is not None:
                rep['photo']['sent'] = True                       # the photo left with this request, or with an earlier attempt's (stored: true, not false)
                if note.get('stored'):
                    rep['photo']['sent_by_earlier_attempt'] = True
            data, mime = _fit_png(data, role) if role == 'hero' else _fit(data, mime, label=role)
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; the picture is absent, nothing replaces it
            out.booked.pop(role, None)
            if ph is not None and note.get('photo_request_made'):
                rep['photo']['sent'] = 'unknown'                  # the request went out and did not come back whole: say that, not "no"
            why = f'{type(exc).__name__}: {str(exc)[:200]}'
            rep['failed'].append({'role': role, 'reason': why, **({'quote': note['quote']} if 'quote' in note else {})})
            _role(out, role, kind, reason=why, quoted=note.get('quote'))
            rep['failed'][-1]['asked'] = True                    # Google was asked and could not draw it: the build stops (builder._stop_on_art_failure)
            rep['failed'][-1]['outside'] = outside(exc)
            continue
        path = (HERO_PATH if role == 'hero' else STAGE_PATH).format(n=role.split('-')[-1], ext=EXT[mime])
        out.files[path] = (data, mime)
        out.booked.pop(role, None)
        if role == 'hero':
            out.hero = path
        else:
            out.stages.append(path)
        rep['images'].append({**{k: v for k, v in note.items() if k not in ('requested', 'photo_request_made', 'stored')}, 'path': path, 'bytes': len(data),
                              'sha256': hashlib.sha256(data).hexdigest(), 'source': 'provider'})
        _role(out, role, kind, source=_source(provider), path=path, quoted=note.get('quote'), note=STORED_NOTE if note.get('stored') else None)
    _cost(out, provider, build_id)
    return out


# ---- the room in the game's files --------------------------------------------------------------------------------------------------------------------
# A picture is carried as base64 text in the game's files, which have one ceiling (game_free.flag.repo_chars). The room of a NEW picture is taken on the
# calling thread BEFORE anything is sent, at the largest size it may have: nothing that was paid for is refused for size afterwards.
def chars_of(n_bytes: int) -> int:
    """The characters one file of `n_bytes` takes in the game's files (base64 and its envelope line)."""
    return -(-n_bytes * 4 // 3) + 120


def _book_room(art: ArtResult, provider, build_id: str, role: str, chars: int) -> bool:
    """False: a new picture for `role` does not fit and must not be asked. A role this build already asked for is paid: it is booked and never refused."""
    if art.char_room is None:
        return True
    with art.lock:
        held = sum(chars_of(len(data)) for data, _mime in art.files.values()) + sum(art.booked.values())
        if role not in art.booked and role not in _used(art, provider, build_id) and held + chars > art.char_room:
            return False
        art.booked[role] = chars
        return True


def _size_cut(art: ArtResult, role: str, kind: str) -> str:
    """The reason of a picture that was not asked because it would not fit, written in the report (art.json and the build's evidence) and the log."""
    why = f'no room left in the files of the game ({art.char_room:,} characters may hold pictures, each counted at the largest size it may take): not asked'
    art.report.setdefault('size_cut', []).append({'role': role, 'kind': kind})
    logging.getLogger(__name__).warning('GAME_ART_SIZE_CUT %s (%s): %s', role, kind, why)
    return why


# ---- the cap, the per-role report ----------------------------------------------------------------------------------------------------------------------
# The cap of MAX_IMAGES is per BUILD (the review of #842, S1): it is counted from the provider's durable journal (the idempotency keys of this build's
# art: art_prefix), so a re-queued attempt or a zombie worker of the same build sees what the other one asked. A role already in the journal is reused,
# never counted twice. A provider with no journal (a test double, another make) is counted in this process. The worker also wraps the journal in
# image_provider.CappedJournal, which refuses the 21st key in the same database transaction that would write it (the race of two workers).
SAVED_NOTE = 'a saved character: the picture kept by an earlier build, nothing asked or paid'
STORED_NOTE = 'the picture an earlier attempt of this build paid for: reused, nothing asked or quoted again'


def _journal(provider):
    j = getattr(provider, 'journal', None)
    return j if j is not None and callable(getattr(j, 'keys_with_prefix', None)) else None


def _used(art: ArtResult, provider, build_id: str) -> set:
    """The roles that count against the cap now (the caller holds art.lock): in the journal (or asked in this process) and those holding a slot."""
    journal, prefix = _journal(provider), art_prefix(build_id)
    if journal is not None:
        roles = {k[len(prefix):].rsplit(':', 1)[0] for k in journal.keys_with_prefix(prefix)}
    else:
        roles = set(art.local)
    return roles | art.pending


def counted(art: ArtResult, provider, build_id: str) -> int:
    with art.lock:
        return len(_used(art, provider, build_id)) + art.extra


def paid_sprites(art: ArtResult, provider, build_id: str) -> set:
    """The sprite roles this build already asked (the journal's, so also after a restart): they hold their slots and are never planned out."""
    with art.lock:
        return {r[len('sprite-'):] for r in _used(art, provider, build_id) if r.startswith('sprite-')}


def _take_slot(art: ArtResult, provider, build_id: str, role: str) -> bool:
    """A slot for `role` (its key role: 'hero', 'stage-2', 'sprite-bat'), taken BEFORE anything is sent. True when the role already counts (reused,
    not counted twice) or the cap has room; False: the role is NOT asked and the caller says why."""
    with art.lock:
        used = _used(art, provider, build_id)
        if role not in used and len(used) + art.extra >= MAX_IMAGES:
            return False
        art.pending.add(role)
        return True


def _settle_slot(art: ArtResult, role: str, note: dict) -> None:
    """The request of `role` ended. When it may have reached the provider it counts from now on (the journal holds it, or this process does); a
    request refused before it left (no price, over a money cap, no transparent model) spent nothing and frees its slot."""
    with art.lock:
        art.pending.discard(role)
        if note.get('requested'):
            art.local.add(role)


def _source(provider) -> str:
    name = str(getattr(provider, 'name', type(provider).__name__))
    return 'google' if name.startswith('gemini') or 'google' in name.lower() else name


def _role(art: ArtResult, role: str, kind: str, *, source: str = 'fallback', reason: str | None = None, path: str | None = None,
          quoted=None, note: str | None = None) -> None:
    """One row of the report per role: where its picture came from (google, or fallback = drawn in code), why it fell back, and the quote it was asked at."""
    row = {'role': role, 'kind': kind, 'source': source, 'reason': reason, 'quoted_usd': quoted if quoted not in ('unknown', 'unreadable') else None, 'path': path}
    if note:
        row['note'] = note
    rows = art.report.setdefault('roles', [])
    rows[:] = [r for r in rows if r['role'] != role] + [row]


def _cost(art: ArtResult, provider, build_id: str) -> None:
    art.report['cost'] = {'quoted_usd': str(art.spend['quoted']), 'image_cap_usd': str(MAX_IMAGE_USD), 'build_cap_usd': str(build_cap(provider)),
                          'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}
    art.report.setdefault('cap', {}).update(max_images=MAX_IMAGES, counted=counted(art, provider, build_id))


def fallbacks(report: dict) -> list[dict]:
    """Every role that was drawn in code instead of by the provider, with its reason: what the build's evidence names."""
    return [{'role': r['role'], 'kind': r.get('kind'), 'reason': r.get('reason')} for r in (report or {}).get('roles', []) if r.get('source') == 'fallback']


LIBRARY_RETRY_S = (0.2, 1.0)          # a storage that did not answer is asked again this often before the character is called unread


def _read_saved(characters, key: str):
    """(the kept entry and bytes or None, the error or None). An entry that cannot be trusted is not asked again."""
    from .game_motion_library import Untrusted
    for wait_s in (*LIBRARY_RETRY_S, None):
        try:
            return characters.saved(key), None
        except Untrusted as exc:
            return None, exc
        except Exception as exc:        # noqa: BLE001 -- returned to the caller, which says it
            if wait_s is None:
                return None, exc
            time.sleep(wait_s)


def _said(exc) -> str:
    """What the report (and so .omni/*.json, served with the game) says of a library error: our own words or the error's type, never a storage's message."""
    from .game_motion_library import Untrusted
    return str(exc) if isinstance(exc, Untrusted) else type(exc).__name__


def _saved_character(characters, art: ArtResult, role: str, key: str):
    """(entry, bytes) of the kept picture of this character, else None. One that is missing or damaged, or a library that cannot be read, is said on
    the report and the character is drawn."""
    from .game_motion_library import Untrusted
    hit, exc = _read_saved(characters, key)
    if exc is not None:
        unread = not isinstance(exc, Untrusted)          # the storage did not answer: what is kept may be good, so it is not replaced and no clip is bought again
        _library_note(art, 'errors', {'role': role, 'reason': f'{_said(exc)}: the character is drawn again' + (', not kept, and its motions are not bought until the library is read' if unread else ''),
                                      **({'unread': True, 'key': key} if unread else {})})
        logging.getLogger(__name__).warning('GAME_CHARACTER_LIBRARY %s: %s', role, exc)
    return hit


def reread_characters(art: ArtResult, characters) -> None:
    """Before the videos of every round: a character whose kept picture could not be read is asked again, so one failed read does not hold its motions for the
    rest of the build and its continuations. Nothing kept: the new drawing is kept. The same picture, or another one that IS kept: the kept one is the
    character (nothing was bought for the new drawing, its motions were held)."""
    from .game_motion_library import Untrusted
    if characters is None:          # no library for this build: nothing was read, so there is nothing to ask again
        return
    for e in (art.report.get('character_library') or {}).get('errors', []):
        role, path = e['role'], art.sprites.get(e['role'])
        if not e.get('unread') or path is None or art.motions.get(role):
            continue
        hit, exc = _read_saved(characters, e['key'])
        if exc is not None and not isinstance(exc, Untrusted):
            continue
        data, mime = art.files[path]
        e.pop('unread')
        e['reason'] = 'the character library was read in a later round'
        row = next((r for r in art.report.get('roles', []) if r['role'] == role), {})
        if hit is None:
            if row.get('from_photo'):
                continue
            try:
                characters.save(e['key'], data, {'role': role, 'kind': row.get('kind'), 'mime': mime, 'style': art.look}, again=exc is not None)
            except Exception as failed:        # noqa: BLE001 -- the picture is in the game whatever happens here
                _library_note(art, 'errors', {'role': role, 'reason': f'{_said(failed)}: the character was not kept'})
                logging.getLogger(__name__).error('GAME_CHARACTER_LIBRARY %s was not kept: %s', role, failed)
        elif hit[0]['sha256'] != hashlib.sha256(data).hexdigest():
            art.files[path] = (hit[1], hit[0]['mime'])
            if 'from_photo' in row:
                row['from_photo'] = False
            drawn = art.report['character_library']['drawn']
            drawn[:] = [r for r in drawn if r != role]
            _library_note(art, 'reused', {'role': role, 'sha256': hit[0]['sha256']})


def _keep_character(characters, art: ArtResult, role: str, key: str, data: bytes, facts: dict) -> None:
    errors = [e for e in art.report.get('character_library', {}).get('errors', []) if e['role'] == role]
    _library_note(art, 'drawn', role)
    if any(e.get('unread') for e in errors):
        return
    again = bool(errors)          # what could not be trusted is replaced
    try:
        characters.save(key, data, facts, again=again)
    except Exception as exc:        # noqa: BLE001 -- the picture is in the game whatever happens here; the loss is on the report
        _library_note(art, 'errors', {'role': role, 'reason': f'{_said(exc)}: the character was not kept'})
        logging.getLogger(__name__).error('GAME_CHARACTER_LIBRARY %s was not kept: %s', role, exc)


def _library_note(art: ArtResult, what: str, entry) -> None:
    """art.report['character_library']: {'reused': [...], 'drawn': [roles], 'errors': [...]}; only a build with the library has it."""
    book = art.report.setdefault('character_library', {'reused': [], 'drawn': [], 'errors': []})
    if entry not in book[what]:
        book[what].append(entry)


def draw_sprites(provider, art: ArtResult, *, build_id: str, sprites: list[dict], reference: str | None = None, consent: str | None = None,
                 parallel: int = ART_PARALLEL, budget_s: float | None = None, drain_s: float = ART_DRAIN_S, progress=None, time_left=None,
                 characters=None) -> ArtResult:
    """Ask the provider for every sprite the game named (parse_sprites) that this build has not decided yet: a TRANSPARENT picture each, in the game's one
    style, within MAX_IMAGES per build. At most `parallel` requests at a time, and within `budget_s` seconds of wall clock for this call: a role not done
    by then is drawn in code with that reason and is NOT decided, so a later round gets its picture from the journal if it landed (no second spend).
    A role decided earlier in this build (a repair round) is never asked again, whatever its new look. A failure, a picture that fails
    game_kit.art.check_image, or the cap: that role is drawn in code (the game's fallback) and the report says why. Never raises for a picture.
    `reference`: 'off' | 'player' (default OMNI_GAME_ART_REFERENCE, game_kit.art.reference_mode): with 'player' the hero (a generated hero sprite, else
    the cartoon of the customer's photo) is sent as the reference image of every other sprite, so the hero is asked first, alone."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from .game_kit.art import check_image, reference_mode
    from .game_look import for_a_person, of_a_photo
    if parallel < 1 or not (budget_s is None or budget_s > 0):
        raise ValueError('parallel is at least 1 and budget_s is a positive number of seconds')
    mode = reference_mode() if reference is None else reference_mode({'OMNI_GAME_ART_REFERENCE': reference})
    rep = art.report
    rep.setdefault('roles', []), rep.setdefault('failed', []), rep.setdefault('images', [])
    english = art.english or 'a 2D game'
    todo = []
    for s in sprites:
        role, kind = s['role'], s['kind']
        if role in art.decided or any(t['role'] == role for t in todo):
            continue
        if kind == 'pose':
            why = _pose_refusal(art, sprites, todo, s, provider, build_id)
            if why:
                art.decided.add(role)
                rep['failed'].append({'role': role, 'reason': why})
                _role(art, role, kind, reason=why)
                continue
        if kind == 'hero' and art.hero and not (art.roster and role != 'hero'):
            art.decided.add(role)
            _role(art, role, kind, reason='the hero is the cartoon of the customer\'s photo (g.hero()): no second hero is asked')
            continue
        todo.append(s)
    # room is booked in the planner's order (who matters most first), a walk's two pictures together
    paid = paid_sprites(art, provider, build_id) if art.char_room is not None else set()          # what this build already asked takes its room first
    ranked = sorted(todo, key=lambda s: (s['role'] not in paid, PLAN_ORDER.index(s['kind']) if s['kind'] in PLAN_ORDER else len(PLAN_ORDER)))
    unfit = {s['role'] for s in ranked if not _book_room(art, provider, build_id, f"sprite-{s['role']}", chars_of(MAX_SPRITE_BYTES))}
    for half, other in (('-walk-a', '-walk-b'), ('-walk-b', '-walk-a')):
        for role in [r for r in unfit if r.endswith(half)]:
            partner = role[:-len(half)] + other
            if any(s['role'] == partner for s in todo) and partner not in paid:
                unfit.add(partner)
                art.booked.pop(f'sprite-{partner}', None)
    for s in [s for s in todo if s['role'] in unfit]:
        why = _size_cut(art, s['role'], s['kind'])
        art.decided.add(s['role'])
        rep['failed'].append({'role': s['role'], 'reason': why})
        _role(art, s['role'], s['kind'], reason=why)
    todo = [s for s in todo if s['role'] not in unfit]
    room = time_left() if callable(time_left) else None
    if budget_s is None:
        budget_s = sprite_budget(len(todo), parallel, room)
    deadline = time.monotonic() + budget_s
    hard_end = float('inf') if room is None else time.monotonic() + max(0.0, room)          # the collection of paid pictures ends inside the build's own time
    over_cap = f'over the cap of {MAX_IMAGES} generated pictures per game: not asked'

    def reference_for(kind):
        if kind == 'hero' or (mode != 'player' and kind != 'pose'):      # a pose is always asked with the hero as reference, whatever the mode says
            return None, False
        heroes = [r['role'] for r in rep['roles'] if r.get('kind') == 'hero' and r['role'] in art.sprites]
        heroes = [h for h in heroes if not any(r['role'] == h and r.get('from_photo') for r in rep['roles'])]          # a hero sprite that was read back and may show the person is no reference
        if heroes:
            return art.files[art.sprites[heroes[0]]], False
        return (art.files[art.hero], True) if art.hero else (None, False)

    def one(s):          # runs in a worker thread: it returns what happened and never touches the report or the files
        role, kind, note = s['role'], s['kind'], {'role': s['role']}
        if time.monotonic() >= deadline:
            return 'late', None, note, None
        with art.lock:
            if f'sprite-{role}' in art.pending:          # its request of an earlier round is still in flight: never a second request for it
                return 'inflight', None, note, None
        try:
            if not _take_slot(art, provider, build_id, f'sprite-{role}'):
                return 'cap', over_cap, note, None
            ref, person = reference_for(kind)
            note['person'] = person
            look, about, subject, cartoon_only = art.look, english, s['look'], False
            if person and of_a_photo(look)[0] != look:          # the reference is the cartoon of a real person and the game is in a look that consent does not cover
                if kind == 'pose':
                    look = of_a_photo(look)[0]                  # the same person: the same cartoon
                else:
                    ref, person = None, False                   # another subject: in the game's look, without the person's picture
                    note['person'] = False
            if person:                                          # what still carries that person's cartoon brings no realistic word with it, from the game's description or from the model's
                cartoon_only, (about, subject) = for_a_person(art.look, english, s['look'])
            try:
                if kind == 'pose' and ref is None:
                    raise ArtError('no hero picture to match: a pose is not asked without the hero as its reference')
                data, mime = _ask_retry(provider, art=art, deadline=min(deadline + drain_s, hard_end), build_id=build_id, role=f'sprite-{role}', purpose=f'game {kind} sprite', ratio=pose_ratio(ref[0]) if kind == 'pose' else '1:1',
                                  prompt=sprite_prompt(about, kind, subject, reference=ref is not None, art_look=look, cartoon_only=cartoon_only), photo=ref,
                                  consent=consent if person else None, shows_person=person, transparent=kind != 'pose', note=note, spend=art.spend, lock=art.lock)
            finally:
                _settle_slot(art, f'sprite-{role}', note)
            if kind == 'pose':                                    # drawn on green with the hero as reference: keyed here, closed on the three failures (key_pose)
                data, mime = key_pose(data, ref[0]), 'image/png'
            if mime != 'image/png':
                raise ArtError(f'a sprite must be a PNG with transparency, not {mime}')
            data, mime = _fit_png(data, role, sides=SPRITE_SIDES, max_bytes=MAX_SPRITE_BYTES)
            why = check_image('item', data, mime)            # the same check as the template path's transparent sprites: a PNG with alpha, its size, its sides
            if why:
                raise ArtError(why)
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; the game draws this role in code
            note['outside'] = outside(exc)
            return 'failed', f'{type(exc).__name__}: {str(exc)[:200]}', note, None
        return 'ok', (data, mime), note, ref

    def apply(s, outcome, value, note, ref):        # the calling thread only
        role, kind = s['role'], s['kind']
        rep['failed'][:] = [f for f in rep['failed'] if not (f['role'] == role and str(f.get('reason')).startswith(ART_NOT_DONE))]          # this round says it anew
        if outcome in ('late', 'inflight'):
            why = (f'not done within the art budget of {budget_s:g} s of this round: drawn in code (a later round reuses its picture if it lands)' if outcome == 'late'
                   else 'its request of an earlier round is still in flight: drawn in code this round, not asked again (a later round reuses its picture)')
            rep['failed'].append({'role': role, 'reason': why})          # the customer's art warning names it (builder._art_warning); not 'asked': it never stops the build
            _role(art, role, kind, reason=why)
            return
        art.decided.add(role)
        art.booked.pop(f'sprite-{role}', None)          # from here its file (when it has one) is what is counted
        if outcome == 'saved':
            entry, data = value
            path = SPRITE_PATH.format(role=role)
            art.files[path], art.sprites[role] = (data, entry['mime']), path
            rep['images'].append({'role': role, 'kind': kind, 'path': path, 'bytes': len(data), 'sha256': entry['sha256'], 'source': 'library'})
            _role(art, role, kind, source=entry.get('provider') or _source(provider), path=path, note=SAVED_NOTE)
            if art.hero:
                rep['roles'][-1]['from_photo'] = False          # the library keeps nothing drawn from a photo
            _library_note(art, 'reused', {'role': role, 'kind': kind, 'sha256': entry['sha256']})
            return
        if outcome in ('cap', 'failed'):
            rep['failed'].append({'role': role, 'reason': value, **({'quote': note['quote']} if 'quote' in note else {})})
            if outcome == 'failed':
                rep['failed'][-1].update(asked=True, kind=kind)
                rep['failed'][-1]['outside'] = note.get('outside', False)          # outside_fault.py
            _role(art, role, kind, reason=value, quoted=note.get('quote'))
            return
        data, mime = value
        path = SPRITE_PATH.format(role=role)
        art.files[path], art.sprites[role] = (data, mime), path
        rep['images'].append({'role': role, 'kind': kind, 'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'source': 'provider',
                              **({'quote': note['quote']} if 'quote' in note else {}), **({'reference': 'hero'} if ref is not None else {}), **({'from_photo': True} if note.get('person') else {})})
        _role(art, role, kind, source=_source(provider), path=path, quoted=note.get('quote'), note=STORED_NOTE if note.get('stored') else None)
        # Was this picture drawn around the cartoon of a real person? What was is kept in no library (game_motion.draw_videos). A picture read back from
        # storage answers by its own request's record, never by today's reference; unknown counts as drawn with the person.
        of_photo = not note.get('without_person') if note.get('stored') else ref is not None and bool(art.hero) and ref[0] == art.files[art.hero][0]
        if art.hero or of_photo:          # the mark stays with the picture also when this round has no photo (the hero was rejected between two attempts)
            rep['roles'][-1]['from_photo'] = of_photo
        if role in keys and not of_photo:
            _keep_character(characters, art, role, keys[role], data, {'role': role, 'kind': kind, 'mime': mime, 'description': str(s['look'])[:2000], 'style': art.look, 'provider': _source(provider)})

    keys: dict = {}          # role -> the key its picture is kept under (the library on, and a character)

    def from_library(s) -> bool:          # the calling thread only, before anything is asked: a kept character takes no slot, no time and no money
        role, kind = s['role'], s['kind']
        if characters is None or kind not in MV.PEOPLE_KINDS:
            return False
        ref, person = reference_for(kind)
        if person:          # drawn around the cartoon of a real person: a drawing made from a photo is not kept
            return False
        keys[role] = characters.key(kind=kind, name=role, description=s['look'], style=art.look, reference=ref[0] if ref else None)
        with art.lock:
            if f'sprite-{role}' in _used(art, provider, build_id):          # this build asked for it already: its own picture is received
                return False
        hit = _saved_character(characters, art, role, keys[role])
        if hit is None:
            return False
        apply(s, 'saved', hit, {'role': role}, None)
        return True

    heard = [time.monotonic()]

    def waited(futures, until):          # the futures still running at `until`; a picture that ends after a long silence is progress of the build
        while futures:
            done, futures = wait(futures, timeout=max(0.0, until - time.monotonic()), return_when=FIRST_COMPLETED)
            if not done:
                break
            if callable(progress) and time.monotonic() - heard[0] >= ART_PROGRESS_EVERY_S:
                heard[0] = time.monotonic()
                progress()
        return futures

    heroes = [s for s in todo if s['kind'] == 'hero']
    rest = [s for s in todo if s['kind'] != 'hero']
    for batch in ([heroes, rest] if mode == 'player' or any(x['kind'] == 'pose' for x in rest) else [heroes + rest]):        # the hero first and alone when the others follow it
        batch = [s for s in batch if not from_library(s)]
        if not batch:
            continue
        pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix='game-art')
        try:
            ordered = sorted(batch, key=lambda s: PLAN_ORDER.index(s['kind']) if s['kind'] in PLAN_ORDER else len(PLAN_ORDER))          # the characters are asked first
            asked = {s['role']: pool.submit(one, s) for s in ordered}
            left = waited(set(asked.values()), deadline)
            left = {f for f in left if not f.cancel()}                # not started: it never takes a slot
            waited(left, min(time.monotonic() + drain_s, hard_end))   # started: it is paid for, so it is collected before the game is packed
            for s in batch:                                           # in the order the game named them
                f = asked[s['role']]
                if f.done() and not f.cancelled():
                    apply(s, *f.result())
                else:
                    apply(s, 'late', None, {'role': s['role']}, None)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    _whole_walks(art)
    _cost(art, provider, build_id)
    return art


def hero_roles(art: ArtResult, sprites: list[dict]) -> set:
    """The heroes of this game: the sprites of kind 'hero' this call names, the ones an earlier round decided, and the cartoon of the customer's photo (g.hero()) when there is one."""
    found = {x['role'] for x in sprites if x['kind'] == 'hero'} | {r['role'] for r in art.report.get('roles', []) if r.get('kind') == 'hero'}
    return (found - {'hero'}) | {'g.hero()'} if art.hero else found          # the row 'hero' of the report IS the cartoon of the photo (generate), not a second hero


def pose_budget() -> int:
    """How many poses a game with ONE hero has room for: MAX_POSES, so that the hero, the STAGES backgrounds and the poses take at most MAX_IMAGES - OTHER_FLOOR and the
    enemies, obstacles and items keep OTHER_FLOOR pictures. The promise holds only while the game has one hero (a pose series is asked for one hero only: _pose_refusal); a hero
    added after the poses were paid is under the ordinary cap of MAX_IMAGES, with no floor."""
    return MAX_POSES


def _pose_refusal(art: ArtResult, sprites: list[dict], todo: list[dict], s: dict, provider=None, build_id: str = '') -> str | None:
    """Why this pose is not asked (the reason goes to the report), or None. Counts only the poses already decided (a pose that was late or in flight is not decided: a
    later round still asks it) and the ones accepted so far in this call. A walk is two pictures: it is taken whole or not at all."""
    role = s['role']
    heroes = hero_roles(art, sprites)
    if len(heroes) > 1:           # a pose is checked against the hero reference of the game, and there is one: with two heroes the second one's pose would be drawn from the first one's picture
        return f'the game names {len(heroes)} heroes {sorted(heroes)}: a pose series is asked only for a game with one hero, so no pose is asked'
    budget = pose_budget()
    decided = {r['role'] for r in art.report.get('roles', []) if r.get('kind') == 'pose' and r['role'] in art.decided and r['role'] != role}
    taken = {t['role'] for t in todo if t['kind'] == 'pose'}
    waiting = {x['role'] for x in sprites if x['kind'] == 'pose' and x['role'] not in art.decided and x['role'] != role}

    def partner_of(r):
        for a, b in (('walk-a', 'walk-b'), ('walk-b', 'walk-a')):
            if r.endswith('-' + a):
                return r[:-len(a)] + b
        return None
    reserved = sum(1 for t in taken if partner_of(t) and partner_of(t) not in taken and partner_of(t) not in art.sprites and partner_of(t) in waiting)
    with art.lock:
        asked = _used(art, provider, build_id)
    paid = {r for r in decided if f'sprite-{r}' in asked}                  # a pose that was ASKED holds its slot of the 40 for good, whether it landed, fell back or was dropped with its walk
    used = len(paid) + len(taken) + reserved
    need, partner = 1, partner_of(role)
    if partner:
        if partner in art.sprites or partner in taken:
            need = 1                                                  # its partner is drawn or asked: this one completes the walk (its slot was reserved)
        elif partner in waiting:
            need = 2                                                  # the partner comes in this call: keep room for both
        else:
            return f'its walk partner {partner!r} is not drawn, so the walk is drawn in code (a walk is two pictures that alternate)'
    if used + need > budget:
        return f'over the {budget} poses this game has room for (the hero, {STAGES} backgrounds and the poses leave {OTHER_FLOOR} pictures for the rest of a game with one hero): not asked'
    return None


def _whole_walks(art: ArtResult) -> None:
    """A walk is two pictures that alternate. When only one of <hero>-walk-a / <hero>-walk-b has a picture (the other fell back, was refused by key_pose, or was never named), the one that
    exists is NOT drawn alone: the whole walk is drawn by the game's code, and the report says why (owner's coordinator, 2026-12-21). The paid request stays counted against the cap."""
    rep = art.report
    poses_ = {r['role'] for r in rep.get('roles', []) if r.get('kind') == 'pose'}
    for role in sorted(art.sprites):
        if role not in poses_:
            continue
        for mine, other in (('-walk-a', '-walk-b'), ('-walk-b', '-walk-a')):
            if role.endswith(mine) and role[:-len(mine)] + other not in art.sprites:
                reason = f'its walk partner {role[:-len(mine)] + other!r} has no picture, so the whole walk is drawn in code (a walk is two pictures that alternate)'
                path = art.sprites.pop(role)
                art.files.pop(path, None)
                rep['images'][:] = [i for i in rep.get('images', []) if i['role'] != role]
                rep['failed'].append({'role': role, 'reason': reason})
                _role(art, role, 'pose', reason=reason)


def public_report(report: dict) -> dict:
    """The report as the game's own files may carry it (.omni/design.json is served with the game): no account id (the consent text names it), no digest of the
    customer's photo. What was sent stays visible as true/false/unknown, with the quotes and the failures."""
    out = {k: v for k, v in (report or {}).items() if k != 'photo'}
    photo = (report or {}).get('photo') or {}
    out['photo'] = {k: photo.get(k) for k in ('given', 'sent', 'reason', 'note', 'other_pictures')}
    if photo.get('sent_by_earlier_attempt'):
        out['photo']['sent_by_earlier_attempt'] = True
    return out


def drawn_from_photo(art) -> set:
    """The roles whose picture shows the person of the customer's photo: the cartoon itself ('hero') and every picture that was drawn with it as its example."""
    return ({'hero'} if getattr(art, 'hero', None) else set()) | {i['role'] for i in (getattr(art, 'report', None) or {}).get('images', []) if i.get('from_photo')}


def strip_bindings(prompt: str) -> str:
    """The request as the model sees it: the platform's upload binding lines (attachment ids, digests, markers) are replaced by a plain
    note of what the picture shows."""
    from .uploaded_assets import _IMAGE_BINDING
    return _IMAGE_BINDING.sub(lambda m: f'[the customer attached picture {m[1]}: {m[7]}]', prompt or '')


def photos_from_request(request: dict, *, pool, store) -> list:
    """The customer's own pictures bound in the approved request, as [(bytes, mime, what it shows, role)], read through the platform's one attachment
    repository (owner and project checked, digest checked). [] when the request binds none. A binding that cannot be read RAISES (ArtError)."""
    from .uploaded_assets import _IMAGE_BINDING
    found = list(_IMAGE_BINDING.finditer(request.get('prompt') or ''))
    if not found:
        return []
    if pool is None or store is None:
        raise ArtError('the request has uploaded pictures and there is no attachment storage to read them from')
    from .attachments import AttachmentRepository
    repo, out = AttachmentRepository(pool, store), []
    for m in found:
        try:
            row = repo.get(project_id=request.get('public_project_id'), account_id=str(request['user_id']), attachment_id=m[2])
            if row['sha256'] != m[3]:
                raise ArtError(f'uploaded picture {m[1]}: its digest changed since the brief')
            out.append((repo.read(row), row['mime'], m[7], m[6]))          # (bytes, mime, what it shows, the role the customer gave it: person|product|place|other)
        except ArtError:
            raise
        except KeyError as exc:
            raise ArtError(f'uploaded picture {m[1]} is not this customer\'s or this project\'s: {exc}') from exc
        except Exception as exc:  # noqa: BLE001 -- the stored object is gone (R2 says ClientError NoSuchKey, not KeyError): the clear error, not a raw store exception
            from .media_store import _absent
            if _absent(exc):
                raise ArtError(f'uploaded picture {m[1]} is no longer in storage ({type(exc).__name__})') from exc
            raise
    return out


def pick_person(photos) -> tuple[tuple | None, str | None, str | None]:
    """The picture that becomes the hero, as (photo, why-none, defaulted). `photos` are (bytes, mime, shows, role) as `photos_from_request` returns them.
    Exactly one marked `person` is the one. Owner's order 2026-12-18 (the coordinator approved it): when the owner's game brief carries ONE picture and its
    role is not an explicit other one (`product`, `place`), it is the person, the report says it was a default, and the preview card lets the owner reject it.
    Several pictures, or one the owner marked as a product or a place: none is sent (which one shows the person is not known)."""
    persons = [p for p in photos if len(p) > 3 and p[3] == 'person']
    if len(persons) == 1:
        return (persons[0][0], persons[0][1]), None, None
    if len(photos) == 1 and (photos[0][3] if len(photos[0]) > 3 else 'other') == 'other':
        return (photos[0][0], photos[0][1]), None, "the only picture of the brief was taken as the person (its role is 'other', not a product or a place)"
    if not photos:
        return None, None, None
    return None, (f'{len(photos)} picture(s) were given and {len(persons)} of them are marked as the person: '
                  'which one shows the person is not known, so none was sent and no hero was made'), None


SHEET_PATH = 'assets/148ai-sheet-{role}-{action}-{i}.png'


def sheet_jobs(art: ArtResult) -> list[tuple[str, str, str]]:
    """(role, kind, action) of the sheets this build may still ask: step 1 is the HERO only, two sheets (walk, action). Enemies and the boss keep their one picture until a real build
    has shown what a sheet costs and how often the cells pass key_sheet (the reviewer's decision on #888). Only a role whose picture Google drew has a sheet (the sheet is asked with that
    picture as the reference); the cartoon of the customer's photo has none in step 1 (its sheet would need the photo's consent). At most 2 pictures, taken after this round's roles
    were decided, so a role the model names in a later repair round is still inside MAX_IMAGES (40) with 2 slots used."""
    kinds = {r['role']: r['kind'] for r in art.report.get('roles', []) if r.get('kind')}
    return [(role, 'hero', action) for role in sorted(r for r in art.sprites if kinds.get(r) == 'hero') for action in SHEET_ACTIONS]


def draw_sheets(provider, art: ArtResult, *, build_id: str, parallel: int = ART_PARALLEL, budget_s: float = ART_BUDGET_S) -> ArtResult:
    """Ask for the animation sheets (SHEET_ACTIONS) of the characters that have a picture: ONE picture each, 2x2 frames, drawn on green with that character's picture as the reference,
    cut by key_sheet. Inside the cap of MAX_IMAGES and MAX_BUILD_USD like every picture: the slot is taken once per sheet (its key is `sheet-<role>-<action>`; the one retry of _ask_retry
    uses the same key, so it is never counted twice and never goes over the cap). A sheet that fails (the request, the key, a cell empty or cut, the feet not on one line) is thrown away whole:
    the character stays in its idle picture, nothing is drawn in code and no other picture is put in its place; the report says the role, the action and the reason. Never raises for a picture."""
    from concurrent.futures import ThreadPoolExecutor, wait
    if parallel < 1 or not budget_s > 0:
        raise ValueError('parallel is at least 1 and budget_s is a positive number of seconds')
    rep = art.report
    rep.setdefault('sheets', []), rep.setdefault('sheets_failed', [])
    english = art.english or 'a 2D game'
    deadline = time.monotonic() + budget_s
    todo = [j for j in sheet_jobs(art) if f'sheet-{j[0]}-{j[2]}' not in art.decided]
    for role, kind, action in list(todo):
        if not _book_room(art, provider, build_id, f'sheet-{role}-{action}', SHEET_FRAMES * chars_of(MAX_SPRITE_BYTES)):
            art.decided.add(f'sheet-{role}-{action}')
            rep['sheets_failed'].append({'role': role, 'action': action, 'reason': _size_cut(art, f'sheet-{role}-{action}', kind), 'asked': False})
            todo.remove((role, kind, action))

    def one(job):        # a worker thread: it returns what happened and never touches the report or the files
        role, kind, action = job
        key = f'sheet-{role}-{action}'
        note = {'role': key}
        if time.monotonic() >= deadline:
            return 'late', None, note
        with art.lock:
            if key in art.pending:
                return 'inflight', None, note
        try:
            if not _take_slot(art, provider, build_id, key):
                return 'cap', f'over the cap of {MAX_IMAGES} generated pictures per game: the {action} sheet is not asked', note
            ref = art.files[art.sprites[role]]
            try:
                data, _mime = _ask_retry(provider, new_key=False, deadline=deadline, build_id=build_id, role=key, purpose=f'game {kind} {action} sheet', ratio=SHEET_RATIO, prompt=sheet_prompt(english, action, art.look),
                                         photo=ref, consent=None, shows_person=False, transparent=False, note=note, spend=art.spend, lock=art.lock)
            finally:
                _settle_slot(art, key, note)
            frames = [_fit_png(f, f'{role} {action} frame {i + 1}', sides=SPRITE_SIDES, max_bytes=MAX_SPRITE_BYTES)[0] for i, f in enumerate(key_sheet(data))]
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; the sheet is dropped whole
            return 'failed', f'{type(exc).__name__}: {str(exc)[:240]}', note
        return 'ok', frames, note

    if todo:
        pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix='game-sheet')
        try:
            futures = {pool.submit(one, j): j for j in todo}
            done, _late = wait(futures, timeout=max(0.0, deadline - time.monotonic()))
            for f in futures:
                role, kind, action = futures[f]
                key = f'sheet-{role}-{action}'
                outcome, value, note = f.result() if f in done else ('late', None, {'role': key})
                if outcome in ('late', 'inflight'):
                    rep['sheets_failed'].append({'role': role, 'action': action, 'reason': 'not done within the art budget of this round' if outcome == 'late' else 'its request of an earlier round is still in flight', 'asked': False})
                    continue
                art.booked.pop(key, None)
                art.decided.add(key)
                if outcome != 'ok':
                    rep['sheets_failed'].append({'role': role, 'action': action, 'reason': value, 'asked': outcome == 'failed'})
                    continue
                paths = []
                for i, frame in enumerate(value):
                    path = SHEET_PATH.format(role=role, action=action, i=i)
                    art.files[path] = (frame, 'image/png')
                    paths.append(path)
                art.sheets.setdefault(role, {})[action] = paths
                rep['sheets'].append({'role': role, 'action': action, 'frames': SHEET_FRAMES, 'grid': 'x'.join(str(n) for n in SHEET_GRID), 'paths': paths, 'foot_tolerance': SHEET_FOOT_TOLERANCE,
                                      'min_figure': SHEET_MIN_FIGURE, 'basis': SHEET_BASIS, 'sha256': [hashlib.sha256(files).hexdigest() for files in (art.files[q][0] for q in paths)]})
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    _cost(art, provider, build_id)
    return art


def run_sprites(plan: ArtPlan, art: ArtResult, *, build_id: str, sprites: list[dict], progress=None, time_left=None) -> ArtResult:
    draw_sprites(plan.provider, art, build_id=build_id, sprites=sprites, consent=plan.consent, progress=progress, time_left=time_left, characters=plan.characters)
    return draw_sheets(plan.provider, art, build_id=build_id) if sheets_mode() == 'on' else art


def run_plan(plan: ArtPlan, *, build_id: str, description: str, char_room: int | None = None, stages: int = STAGES) -> ArtResult:
    return generate(plan.provider, build_id=build_id, description=description, translate=plan.translate, photo=plan.photo, consent=plan.consent, photo_note=plan.photo_note,
                    line=plan.line,
                    stages=stages, char_room=char_room, ready_hero=plan.ready_hero, look=plan.look, look_note=plan.look_note)


def add_stages(plan: ArtPlan, art: ArtResult, *, build_id: str, stages: int) -> ArtResult:
    """The stage backgrounds of a game whose number of stages was not known when its hero was made (game_motion_plan)."""
    return generate(plan.provider, build_id=build_id, description='', translate=plan.translate, look=plan.look, look_note=plan.look_note, stages=stages, into=art)
