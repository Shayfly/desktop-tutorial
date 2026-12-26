"""The interface pictures of a free game: the frame of a health bar and the frame of the score, drawn by Google and never by code (the owner 2026-12-25: "הכל בציור ולא בקוד").

One picture, a 2 by 2 sheet of four parts on flat green (`sheet_prompt`), is cut here (`cut_parts`) and checked as PARTS: key_sheet of game_studio_art checks characters, whose feet stand on one
line. A frame has a hole in its middle, where the kit draws what changes every moment (the fill of a bar, the letters of the score); its place and its corners are measured from the picture.

The SHARED SET is that sheet made once, kept in game_free/ui/ (`shared_set`). It is made only by the owner: the button Actions, `google-game-parts`, Run
workflow (scripts/google_image_smoke.py game_parts; one picture), and it enters the repository by a pull request with the files of that run's artifact.
While game_free/ui/parts.json does not exist the feature is off: no game carries a frame, no writer is told of g.hud.bar, and nothing is drawn by code in its place.
Tests: tests/test_game_parts.py, tests/test_game_free_frames_browser.py. Mutations: tests/negative_controls/game_parts.json, game_free_frames.json."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from .game_studio_art import _GREEN, ArtError, POSE_ASPECT_TOLERANCE, STYLE, key_pose

SHARED = Path(__file__).resolve().parent / 'game_free' / 'ui'
SCHEMA = '148ai.game-parts/1'
PARTS = ('round', 'wide', 'panel', 'bar')          # the cells in reading order
FRAMES = ('panel', 'bar')                          # the parts with a hole: what the kit uses today. The two buttons are cut and kept for the touch buttons and the screens (after #942)
SHAPE = {'round': (0.8, 1.25), 'wide': (1.6, 6.0), 'panel': (1.1, 3.0), 'bar': (2.5, 12.0)}          # width / height of what was drawn, least and most
MIN_HOLE = {'panel': (0.6, 0.45), 'bar': (0.6, 0.3)}          # the least share of the frame's width and height that its hole takes: a thinner one has no room for the letters
MAX_SIDE, MAX_PART_BYTES = 512, 120_000
EDGE = 2                                           # pixels from the edge of its cell that a part must not reach
MAX_SPECKS, SPECK = 60, 0.02                      # loose pieces that are dropped: how many, and the largest as a share of the part
BASIS = 'estimate, not measured: tuned after the first real sheet'


def sheet_prompt(look: str | None = None) -> str:
    return '\n'.join([
        look or STYLE,
        'The interface parts of a video game, on one sheet: a 2 by 2 grid of four equal square cells, in reading order. Cell 1: a round button, a plain glossy disc with a rim. Cell 2: a wide button, a '
        'plain glossy rounded rectangle about three times as wide as it is tall. Cell 3: an empty FRAME for a score board, a rounded rectangle about one and a half times as wide as it is tall. '
        'Cell 4: an empty FRAME for a health bar, a long rounded rectangle about four times as wide as it is tall.',
        'The two frames are only a rim, the same thickness all around: inside the rim there is the same flat green as outside it, and nothing else. The rim is closed. The two buttons are solid.',
        'Each cell holds ONE whole part, seen straight from the front, level, in the middle of its cell, with an empty margin around it that touches no edge of the cell. '
        + _GREEN.replace('on the character', 'on the parts').replace('no frame, ', '') + '. No text, no letters, no numbers, no icons, no hearts, no character and no grid lines.'])


def _hole(alpha):
    """(x, y, w, h, r) of the largest clear area that the part closes in: its box, and the radius of its rounded corners; None when nothing is closed in."""
    import numpy as np
    from PIL import Image, ImageDraw
    w, h = alpha.size
    room = Image.new('L', (w + 2, h + 2), 0)          # a clear ring around the part, so that all of the outside is one area
    room.paste(alpha.point(lambda a: 255 if a > 40 else 0), (1, 1))
    ImageDraw.floodfill(room, (0, 0), 128)
    best = None
    while True:
        left = np.argwhere(np.asarray(room) == 0)
        if not len(left):
            return best and best[:5]
        y, x = (int(v) for v in left[0])
        ImageDraw.floodfill(room, (x, y), 200)
        at = np.argwhere(np.asarray(room) == 200)
        (y0, x0), (y1, x1) = at.min(axis=0), at.max(axis=0)
        bw, bh, area = int(x1 - x0 + 1), int(y1 - y0 + 1), len(at)
        room = room.point(lambda v: 64 if v == 200 else v)
        if best is None or area > best[5]:
            r = min(bw, bh) / 2 if area < bw * bh * 0.5 else min((max(0, bw * bh - area) / 0.8584) ** 0.5, min(bw, bh) / 2)          # a rounded rectangle lacks (4 - pi) r^2 of its box
            best = (int(x0) - 1, int(y0) - 1, bw, bh, int(round(r)), area)


def _one_part(im, name: str):
    """The picture with its largest connected part only, cropped to it: a stray speck beside a frame would move its rim, one inside its hole would be drawn over the fill. Raises ArtError when what is
    beside the part is no speck."""
    import numpy as np
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    seen, areas = im.getchannel('A').point(lambda a: 255 if a > 40 else 0), []
    for _ in range(MAX_SPECKS + 1):
        left = np.argwhere(np.asarray(seen) == 255)
        if not len(left):
            break
        y, x = (int(v) for v in left[0])
        ImageDraw.floodfill(seen, (x, y), 200)
        now = seen.point(lambda v: 255 if v == 200 else 0)
        areas.append((int((np.asarray(now) == 255).sum()), now))
        seen = seen.point(lambda v: 0 if v == 200 else v)
    else:
        raise ArtError(f'the part {name} has more than {MAX_SPECKS} loose pieces around it')
    areas.sort(key=lambda a: -a[0])
    if len(areas) > 1 and areas[1][0] > SPECK * areas[0][0]:
        raise ArtError(f'the part {name} is not one part: a second piece of {areas[1][0]} pixels stands beside its {areas[0][0]}')
    out = im.copy()
    out.putalpha(ImageChops.darker(im.getchannel('A'), areas[0][1].filter(ImageFilter.MaxFilter(3))))          # its soft edge stays
    return out.crop(areas[0][1].getbbox())


def cut_parts(data: bytes) -> dict:
    """{part: {'png', 'w', 'h', and of a frame 'window': [x, y, w, h], 'r'}} of a sheet Google drew. Raises ArtError, naming the part, when anything is wrong: one bad part fails the sheet, and
    nothing is drawn in its place."""
    from PIL import Image, UnidentifiedImageError
    try:
        sheet = Image.open(io.BytesIO(data))
        sheet.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ArtError(f'the sheet of parts is not an image: {exc}') from exc
    w, h = sheet.size
    if abs(w / h - 1) > POSE_ASPECT_TOLERANCE:
        raise ArtError(f'the sheet of parts is {w}x{h}: not the square it was asked at')
    cw, ch, out = w // 2, h // 2, {}
    for i, name in enumerate(PARTS):
        x, y = (i % 2) * cw, (i // 2) * ch
        buf = io.BytesIO()
        sheet.crop((x, y, x + cw, y + ch)).convert('RGB').save(buf, format='PNG')
        try:
            im = Image.open(io.BytesIO(key_pose(buf.getvalue(), buf.getvalue()))).convert('RGBA')
        except ArtError as exc:
            raise ArtError(f'the part {name}: {str(exc).replace("the pose", "the picture").replace("character", "part")}') from exc
        box = im.getchannel('A').point(lambda a: 255 if a > 40 else 0).getbbox()
        if box is None or box[0] < EDGE or box[1] < EDGE or box[2] > im.width - EDGE or box[3] > im.height - EDGE:
            raise ArtError(f'the part {name} touches the edge of its cell (box {box} of {im.width}x{im.height}): it is cut off')
        im = _one_part(im.crop(box), name)
        if max(im.size) > MAX_SIDE:
            k = MAX_SIDE / max(im.size)
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        shape = im.width / im.height
        if not SHAPE[name][0] <= shape <= SHAPE[name][1]:
            raise ArtError(f'the part {name} is {shape:.2f} times as wide as it is tall, asked {SHAPE[name][0]} to {SHAPE[name][1]}')
        hole = _hole(im.getchannel('A'))
        part = {'w': im.width, 'h': im.height}
        if name in FRAMES:
            if hole is None or hole[2] < MIN_HOLE[name][0] * im.width or hole[3] < MIN_HOLE[name][1] * im.height:
                raise ArtError(f'the frame {name} has no closed empty middle ({"none" if hole is None else f"{hole[2]}x{hole[3]}"} of {im.width}x{im.height}): the fill or the letters have no room')
            part.update(window=list(hole[:4]), r=hole[4])
        elif hole is not None and hole[2] * hole[3] > 0.01 * im.width * im.height:
            raise ArtError(f'the button {name} has a hole in it ({hole[2]}x{hole[3]} of {im.width}x{im.height})')
        buf = io.BytesIO()
        im.save(buf, format='PNG', optimize=True)
        if buf.tell() > MAX_PART_BYTES:          # fewer colours, the same picture: a flat cartoon part does not need sixteen million
            buf = io.BytesIO()
            im.quantize(colors=256, method=Image.Quantize.FASTOCTREE).save(buf, format='PNG', optimize=True)
            if buf.tell() > MAX_PART_BYTES:
                raise ArtError(f'the part {name} is {buf.tell():,} bytes, at most {MAX_PART_BYTES:,}')
        out[name] = {'png': buf.getvalue(), **part}
    return out


def write_set(folder: Path, parts: dict, source: dict) -> None:
    """The files of a shared set: one PNG for each part, and parts.json with their sizes, their sums and where they came from."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in PARTS:
        (folder / f'{name}.png').write_bytes(parts[name]['png'])
    rows = {n: {**{k: v for k, v in parts[n].items() if k != 'png'}, 'sha256': hashlib.sha256(parts[n]['png']).hexdigest()} for n in PARTS}
    (folder / 'parts.json').write_text(json.dumps({'schema': SCHEMA, 'parts': rows, 'source': source}, indent=1, sort_keys=True) + '\n', encoding='utf-8')


def shared_set(folder: Path | None = None) -> dict | None:
    """The set the kit carries, as cut_parts gives it; None while there is none. A set that is there and does not fit its own list raises ValueError."""
    folder = SHARED if folder is None else folder
    if not (folder / 'parts.json').is_file():
        return None
    doc = json.loads((folder / 'parts.json').read_text(encoding='utf-8'))
    if doc.get('schema') != SCHEMA or set(doc.get('parts') or {}) != set(PARTS):
        raise ValueError(f'{folder / "parts.json"} is not a list of the parts {PARTS}')
    out = {}
    for name, row in doc['parts'].items():
        png = (folder / f'{name}.png').read_bytes()
        if hashlib.sha256(png).hexdigest() != row['sha256']:
            raise ValueError(f'{name}.png is not the picture parts.json lists')
        out[name] = {'png': png, **{k: v for k, v in row.items() if k != 'sha256'}}
    return out


def _entry(name: str, part: dict) -> dict:
    return {'path': f'assets/148ai-ui-{name}.png', **{k: v for k, v in part.items() if k != 'png'}}


def attach(art) -> None:
    """The frames of the shared set, on the art of a new build (game_studio_art.ArtResult.ui). Without a set nothing changes. A set that cannot be read is said in the report and the log; the
    game is then built without frames."""
    from .game_free.assemble import _frame
    try:
        found = shared_set()
        for name in FRAMES if found else ():
            if not _frame(name, _entry(name, found[name])):
                raise ValueError(f'the frame {name} of the shared set has no usable hole: {_entry(name, found[name])}')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        import logging
        logging.getLogger(__name__).warning('GAME_PARTS_UNREADABLE %s: %s', type(exc).__name__, str(exc)[:200])
        art.report['ui'] = {'set': 'none', 'reason': f'{type(exc).__name__}: {str(exc)[:200]}'}
        return
    if found is None:
        return
    for name in FRAMES:
        art.ui[name] = _entry(name, found[name])
        art.files[art.ui[name]['path']] = (found[name]['png'], 'image/png')
    art.report['ui'] = {'set': 'shared'}


NOTE = ('g.hud.bar(key, {label: "Dan", value: 0..1, color: "#e53935"}) is the health or energy bar of a player, in a frame drawn for the game: call it in init and again when the value changes. At most two '
        'bars: the first stands at the top left, the second at the top right. label is at most 16 characters; color may be left out; g.hud.bar(key, null) takes the bar away. The kit draws the frame, the '
        'fill and the name under the score, and g.safe.top grows by them. In a fight give each of the two fighters one, in place of a g.hud.line. Never draw a bar of your own.')
