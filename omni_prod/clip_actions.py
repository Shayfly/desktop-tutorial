"""One video clip that holds several actions of ONE character, cut into named motions. Pure local code: no provider, no network, no money.

The clip is asked as a shot list (scripts/venice_clip_actions_sample.py): stance, action, stance, action ... A HOLD is a stretch that looks like the
starting picture AND does not move; what lies between two holds is one segment. A walk that turns into a run is one segment with no hold inside: it
is split where the body leans or sinks and the step cycle shortens.

The rule this module exists to keep: a name is given BY ORDER, and only when the number of segments equals the number of actions asked. When the
numbers differ NO segment gets a name. Where the order itself can be seen to be wrong (a "run" that is slower and more upright than the "walk", a
"fall" in which the figure never goes down) the segment keeps its name and is marked not certain. A swap this code cannot see (a punch delivered
where the kick was asked) is NOT detected here: a name by order is only the order.

Every threshold is an ESTIMATE, measured on synthetic clips only (tests/test_clip_actions.py); the measured distances are returned so that a real
clip can tune them.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

WORK_WIDTH = 424              # frames are compared at this width
BLOCK = 2                     # and then averaged in blocks of this side
NUDGE = (-1, 0, 1)            # blocks: two figures are compared at the best of these small shifts, so a jitter of a pixel is not a movement
HOLD_MAX_DIFF = 0.12          # a frame this close to the starting picture (share of the figure's pixels) is in the starting pose (ESTIMATE)
STILL_MAX_DIFF = 0.10         # and this close to the frame STEP_S before it does not move (ESTIMATE)
STEP_S = 1 / 12
MIN_HOLD_S = 0.25             # asked: half a second
MIN_SEGMENT_S = 0.3           # a shorter stretch between two holds is noise, not an action
MIRROR_SHARE = 0.75           # the mirrored frame is closer to the start than the frame itself by this share: the character may be facing the other way
FALL_DOWN_SHARE = 0.6         # a fall ends with the figure at most this share of its standing height (game_motion.DOWN_SHARE)
LEAN_CHANGE = 0.04            # of the standing height: the run leans forward at least this much more than the walk (ESTIMATE)
HEIGHT_CHANGE = 0.05          # or is at least this much lower (ESTIMATE)
CYCLE_SHORTER = 0.8           # or its step cycle is at most this share of the walk's (ESTIMATE)
GAIT_MIN_SIDE_S = 0.8         # a walk and a run shorter than this are not told apart
PAD_S = 1 / 12                # frames of the hold kept at each end of a cut segment


class SplitError(RuntimeError):
    pass


@dataclass
class Frame:
    canvas: object            # the figure alone, put on one anchor and averaged in blocks: float RGB (0..1)
    mask: object              # share of each block that is the figure
    height: float             # of the figure, in work pixels
    lean: float               # x of the upper body minus x of the lower body, work pixels
    legs: float               # width of the lowest 35% of the figure, work pixels
    colour: tuple             # mean colour of the figure (0..255)
    anchor: tuple             # (x of the legs, bottom) before the alignment


@dataclass
class Segment:
    first: int                # frame indices, inclusive
    last: int
    name: str | None = None
    certain: bool = False
    why: str = ''
    clean_start: bool = False
    clean_end: bool = False
    facing: str = 'as at the start'
    colour_drift: float = 0.0             # largest channel difference of the figure's mean colour from the starting picture, 0..255
    seconds: float = 0.0
    gait: dict = field(default_factory=dict)


@dataclass
class Split:
    asked: list
    segments: list
    holds: list               # (first, last)
    fps: float
    seconds: float
    agrees: bool
    why: str
    drift: float              # farthest the figure's anchor moved between two holds, share of the standing height
    to_start: list            # distance of every frame from the starting picture (for tuning)


def read_frame(png: bytes) -> Frame:
    import numpy as np
    from PIL import Image
    with Image.open(io.BytesIO(png)) as src:
        im = src.convert('RGB')
    if im.width != WORK_WIDTH:
        im = im.resize((WORK_WIDTH, max(BLOCK, round(im.height * WORK_WIDTH / im.width))), Image.BILINEAR)
    rgb = np.asarray(im, dtype='float32')
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mask = ~((g > 90) & (g - np.maximum(r, b) > 36))
    h, w = mask.shape
    for y in np.nonzero(mask.sum(axis=1) >= 0.4 * w)[0]:            # the thin dark line a video model draws under the feet (game_motion._strip_ground_line)
        if y > h // 2 and rgb[y][mask[y]].mean() < 90:
            mask[y] = False
    rows, cols = np.nonzero(mask.any(axis=1))[0], np.nonzero(mask.any(axis=0))[0]
    if len(rows) == 0 or mask.sum() < 0.005 * mask.size:
        empty = np.zeros((h // BLOCK, w // BLOCK), dtype='float32')
        return Frame(np.zeros((*empty.shape, 3), dtype='float32'), empty, 0.0, 0.0, 0.0, (0.0, 0.0, 0.0), (w / 2, h))
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    height = bottom - top

    def span(a, z):
        c = np.nonzero(mask[a:z].any(axis=0))[0]
        return (float(c[0]), float(c[-1]) + 1) if len(c) else (float(cols[0]), float(cols[-1]) + 1)
    anchor_x = float(np.nonzero(mask[int(bottom - height * 0.3):bottom])[1].mean())          # a mean, not a box: it moves by parts of a pixel
    legs = span(int(bottom - height * 0.35), bottom)
    upper = np.nonzero(mask[top:int(top + height * 0.4) + 1])[1]
    lower = np.nonzero(mask[int(top + height * 0.6):bottom])[1]
    lean = float(upper.mean() - lower.mean()) if len(upper) and len(lower) else 0.0
    colour = tuple(float(v) for v in rgb[mask].mean(axis=0))
    # put on one anchor (middle of the picture, 92% of its height): a camera that pans does not make the stance a different picture
    moved = np.zeros((h, w, 4), dtype='float32')
    shift, dy = w / 2 - anchor_x, round(h * 0.92) - bottom
    dx = int(np.floor(shift))
    ys, xs = np.nonzero(mask)
    for step, weight in ((0, 1 - (shift - dx)), (1, shift - dx)):          # split between the two pixels: a pan of a part of a pixel changes nothing
        ny, nx = ys + dy, xs + dx + step
        keep = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
        moved[ny[keep], nx[keep], :3] += weight * rgb[ys[keep], xs[keep]] / 255.0
        moved[ny[keep], nx[keep], 3] += weight
    small = moved[:h // BLOCK * BLOCK, :w // BLOCK * BLOCK].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK, 4).mean(axis=(1, 3))
    return Frame(small[..., :3], small[..., 3], float(height), lean, legs[1] - legs[0], colour, (anchor_x, float(bottom)))


def distance(a: Frame, b: Frame, *, mirrored: bool = False) -> float:
    """0 = the same figure, about 1 = nothing in common; measured over the pixels of either figure, not over the green."""
    import numpy as np
    canvas, mask = (b.canvas[:, ::-1], b.mask[:, ::-1]) if mirrored else (b.canvas, b.mask)
    rows, cols = np.nonzero((a.mask > 0) | (mask > 0))
    if len(rows) == 0:
        return 1.0
    top, bottom = max(1, int(rows.min()) - 1), min(mask.shape[0] - 1, int(rows.max()) + 2)          # only the box that holds either figure
    left, right = max(1, int(cols.min()) - 1), min(mask.shape[1] - 1, int(cols.max()) + 2)
    ac, am = a.canvas[top:bottom, left:right], a.mask[top:bottom, left:right]
    best = 1.0
    for dy in NUDGE:
        for dx in NUDGE:
            bc, bm = canvas[top + dy:bottom + dy, left + dx:right + dx], mask[top + dy:bottom + dy, left + dx:right + dx]
            union = float(np.maximum(am, bm).sum())
            if union > 0:
                best = min(best, float(np.maximum(np.abs(ac - bc).mean(axis=2), np.abs(am - bm)).sum() / union))
    return best


def _runs(flags: list) -> list:
    out, i = [], 0
    while i < len(flags):
        if not flags[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(flags) and flags[j + 1]:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


def _period(values: list, fps: float) -> float | None:
    """Seconds of one repetition of a signal (the width of the legs), or None when it has no clear one."""
    import numpy as np
    x = np.asarray(values, dtype='float64')
    x = x - x.mean()
    energy = float((x * x).mean())
    lo, hi = max(2, round(0.15 * fps)), len(x) * 2 // 3
    if energy < 1.0 or hi - lo < 3:          # under one pixel of movement there is nothing to count
        return None
    r = [float((x[:-lag] * x[lag:]).mean()) / energy for lag in range(1, hi + 2)]
    for lag in range(lo, hi):
        v = r[lag - 1]
        if v > 0.35 and v >= r[lag - 2] and v >= r[lag]:
            return lag / fps
    return None


def _gait(frames: list, first: int, last: int, fps: float, ref_h: float) -> tuple[int | None, dict]:
    """Where in frames[first..last] the gait changes, and what was measured on both sides. (None, numbers) when nothing changes."""
    import numpy as np
    n, side = last - first + 1, max(4, round(GAIT_MIN_SIDE_S * fps))
    if n < 2 * side:
        return None, {'note': f'the segment is under {2 * GAIT_MIN_SIDE_S} s: a walk and a run are not told apart in it'}
    part = frames[first:last + 1]
    lean = np.array([f.lean for f in part]) / ref_h
    height = np.array([f.height for f in part]) / ref_h
    step = np.abs(np.diff(np.array([f.legs for f in part]), prepend=part[0].legs)) / ref_h * fps           # how fast the legs open and close
    features = [lean / LEAN_CHANGE, height / HEIGHT_CHANGE, step / max(float(step.mean()), 1e-6) * 2]

    def score(t):
        return sum((t * (n - t) / n) * float(v[:t].mean() - v[t:].mean()) ** 2 for v in features)
    t = max(range(side, n - side + 1), key=score)
    before, after = part[:t], part[t:]
    p1, p2 = _period([f.legs for f in before], fps), _period([f.legs for f in after], fps)
    lean_gain = float(np.median(lean[t:]) - np.median(lean[:t]))
    sink = float(np.median(height[:t]) - np.median(height[t:]))
    shorter = bool(p1 and p2 and p2 <= CYCLE_SHORTER * p1)
    longer = bool(p1 and p2 and p1 <= CYCLE_SHORTER * p2)
    for_it = lean_gain >= LEAN_CHANGE or sink >= HEIGHT_CHANGE or shorter
    against = lean_gain <= -LEAN_CHANGE or sink <= -HEIGHT_CHANGE or longer
    info = {'at_frame': first + t, 'walk_cycle_s': p1, 'run_cycle_s': p2, 'lean_gain': round(lean_gain, 3), 'height_drop': round(sink, 3), 'for': for_it, 'against': against}
    return (first + t if for_it or against else None), info


def split(pngs: list, seconds: float, asked: list) -> Split:
    """`pngs`: every decoded frame, the first one being the picture the clip was asked from. `asked`: the actions in their order, holds not listed."""
    if not asked:
        raise SplitError('no action was asked: there is nothing to name')
    if len(pngs) < 8 or seconds <= 0:
        raise SplitError(f'the clip has {len(pngs)} frames over {seconds} s: too little to cut')
    fps = len(pngs) / seconds
    frames = [read_frame(p) for p in pngs]
    ref = frames[0]
    if ref.height <= 0:
        raise SplitError('the first frame has no figure on green: there is no starting picture to compare with')
    to_start = [distance(f, ref) for f in frames]
    back = max(1, round(STEP_S * fps))
    still = [to_start[i] <= HOLD_MAX_DIFF and distance(frames[i], frames[max(0, i - back)]) <= STILL_MAX_DIFF for i in range(len(frames))]
    holds = [h for h in _runs(still) if (h[1] - h[0] + 1) / fps >= MIN_HOLD_S or h[0] == 0]
    held = [False] * len(frames)
    for a, z in holds:
        held[a:z + 1] = [True] * (z - a + 1)
    spans = [(a, z) for a, z in _runs([not h for h in held]) if (z - a + 1) / fps >= MIN_SEGMENT_S and max(to_start[a:z + 1]) > HOLD_MAX_DIFF]
    segments = [Segment(a, z, clean_start=a > 0 and held[a - 1], clean_end=z + 1 < len(frames) and held[z + 1]) for a, z in spans]

    walk = next((i for i in range(len(asked) - 1) if asked[i] == 'walk' and asked[i + 1] == 'run'), None)
    reversed_gait = False
    if walk is not None and len(segments) == len(asked) - 1:          # walk and run came as one movement, as asked: split that one
        whole = segments[walk]
        at, info = _gait(frames, whole.first, whole.last, fps, ref.height)
        if at is not None:
            segments[walk:walk + 1] = [Segment(whole.first, at - 1, clean_start=whole.clean_start, gait=info),
                                       Segment(at, whole.last, clean_end=whole.clean_end, gait=info)]
            reversed_gait = info['against']
        else:
            whole.gait = info

    agrees = len(segments) == len(asked)
    why = '' if agrees else f'{len(segments)} separate movements were found and {len(asked)} were asked: none is named'
    for i, s in enumerate(segments):
        part = frames[s.first:s.last + 1]
        s.seconds = round(len(part) / fps, 2)
        s.colour_drift = round(max(abs(sum(f.colour[c] for f in part) / len(part) - ref.colour[c]) for c in range(3)), 1)
        flipped = sum(1 for k in range(s.first, s.last + 1) if distance(frames[k], ref, mirrored=True) < MIRROR_SHARE * to_start[k])
        if flipped * 2 > len(part):
            s.facing = 'may be mirrored'
        if not agrees:
            s.why = why
            continue
        s.name, s.certain = asked[i], True
        low = min(f.height for f in part) / ref.height
        if s.name == 'fall' and low > FALL_DOWN_SHARE:
            s.certain, s.why = False, f'asked as a fall and the figure never goes under {low:.0%} of its height'
        elif s.name != 'fall' and part[-1].height / ref.height <= FALL_DOWN_SHARE:
            s.certain, s.why = False, f'asked as {s.name} and the figure ends lying down'
        elif s.facing != 'as at the start':
            s.certain, s.why = False, 'the character may be facing the other way'
    if agrees and walk is not None:
        a, b = segments[walk], segments[walk + 1]
        if not a.gait:          # they came apart with a pause between them: compare the two
            back_to_back = frames[a.first:a.last + 1] + frames[b.first:b.last + 1]
            _at, info = _gait(back_to_back, 0, len(back_to_back) - 1, fps, ref.height)
            a.gait = b.gait = info
            reversed_gait = bool(info.get('against'))
        if reversed_gait:
            for s in (a, b):
                s.certain, s.why = False, 'the second movement is not faster or more forward than the first: walk and run may be swapped or neither is a run'
    anchors = [frames[(a + z) // 2].anchor for a, z in holds]
    drift = max((((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 for p in anchors for q in anchors), default=0.0) / ref.height
    return Split(list(asked), segments, holds, round(fps, 3), seconds, agrees, why, round(drift, 3), [round(v, 3) for v in to_start])


def cut_range(s: Segment, fps: float, total: int) -> tuple[int, int]:
    """(first, end) of the frames of a segment as it is cut: a little of the hold on each side that has one."""
    pad = max(1, round(PAD_S * fps))
    return max(0, s.first - (pad if s.clean_start else 0)), min(total, s.last + 1 + (pad if s.clean_end else 0))
