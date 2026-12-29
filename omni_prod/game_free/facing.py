"""Which way each character's picture faces (the owner, 2026-12-28: a guard walked and struck backwards). The kit draws a character facing right and flips it for left, so a picture that was
drawn facing left is reversed on both sides of the hero. After the pictures and BEFORE any clip is bought (a clip continues its picture), ONE call shows the picture reviewer all the
characters together; a picture that faces left is mirrored here, for nothing. 'front' and 'unsure' change nothing and nothing is bought again.

The call is the reviewer's own (playtest_review.PlaytestReviewer): its model, its cap of the build, its journal slots, and the same gate (the owner's build with OMNI_GAME_PLAYTEST_REVIEW on).
Without it, or when it fails, the build goes on and art.report['facing'] says the pictures were not checked."""
from __future__ import annotations

import hashlib
import io

from . import playtest_review as R

KINDS = ('hero', 'enemy', 'boss', 'npc')
WAYS = ('left', 'right', 'front', 'unsure')
CELL, COLUMNS = 256, 4

SYSTEM = (
    'You are shown one picture: a sheet of numbered cells, each with one game character. For every cell say which way the character FACES, as the viewer sees the picture:\n'
    '- "right": the face, chest and feet are turned toward the right edge of its cell;\n'
    '- "left": they are turned toward the left edge of its cell;\n'
    '- "front": he looks at the viewer, away from the viewer, or is seen from above;\n'
    '- "unsure": you cannot tell, or the thing has no front.\n'
    'Judge the head and the body, not a single outstretched arm. Do not guess: say "unsure".\n'
    'Answer ONE JSON object and nothing else: {"facing": [{"n": <the number of the cell>, "way": "left|right|front|unsure"}]} with one entry for every cell.')
CORRECTION = ('Your last answer was not what was asked for: {why}. Answer again with ONE JSON object of exactly this shape, and nothing else: '
              '{{"facing": [{{"n": 1, "way": "left|right|front|unsure"}}]}} with one entry for every cell.')


class FacingReviewer(R.PlaytestReviewer):
    system, correction = SYSTEM, CORRECTION

    def __init__(self, gateway, *, cells: int, **kwargs):
        super().__init__(gateway, **kwargs)
        self.cells = cells

    def _names(self, shots: dict) -> tuple:
        return ('characters',) if shots.get('characters') and len(shots['characters']) <= R.MAX_PICTURE_BYTES else ()

    def _read(self, data, names: tuple) -> tuple[dict | None, str]:
        rows = data.get('facing') if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None, '"facing" is not a list'
        ways = {}
        for row in rows:
            if not isinstance(row, dict) or row.get('way') not in WAYS or type(row.get('n')) is not int or not 1 <= row['n'] <= self.cells:
                return None, f'an entry is not {{"n": 1..{self.cells}, "way": one of {list(WAYS)}}}'
            ways[row['n']] = row['way']
        if len(ways) != self.cells:
            return None, f'{self.cells} cells were shown and {len(ways)} are answered'
        return {'findings': [{'n': n, 'way': ways[n]} for n in sorted(ways)], 'not_sure': []}, ''


def contact_sheet(pictures: list) -> bytes:
    """The characters side by side on a mid grey, numbered from 1: a JPEG."""
    from PIL import Image, ImageDraw, ImageFont
    columns = min(COLUMNS, len(pictures))
    sheet = Image.new('RGB', (columns * CELL, ((len(pictures) + columns - 1) // columns) * CELL), (128, 128, 128))
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=28)
    for i, data in enumerate(pictures):
        im = Image.open(io.BytesIO(data)).convert('RGBA')
        im.thumbnail((CELL - 16, CELL - 16))
        x, y = (i % columns) * CELL, (i // columns) * CELL
        sheet.paste(im, (x + (CELL - im.width) // 2, y + (CELL - im.height) // 2), im)
        draw.rectangle([x, y, x + CELL - 1, y + CELL - 1], outline=(0, 0, 0), width=2)
        draw.text((x + 8, y + 4), str(i + 1), fill=(0, 0, 0), font=font)
    for quality in (85, 70, 55):
        out = io.BytesIO()
        sheet.save(out, format='JPEG', quality=quality)
        if len(out.getvalue()) <= R.MAX_PICTURE_BYTES:
            break
    return out.getvalue()


def mirrored(data: bytes) -> bytes:
    """The picture flipped left to right, in its own format."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    out = io.BytesIO()
    im.transpose(Image.FLIP_LEFT_RIGHT).save(out, format=im.format, **({'quality': 95} if im.format in ('JPEG', 'WEBP') else {}))
    return out.getvalue()


def _characters(art) -> dict:
    """{role: path} of the character pictures of this build: the hero cartoon and every sprite that is a person of the game."""
    kinds = {r.get('role'): r.get('kind') for r in (art.report or {}).get('roles', [])}
    hero = getattr(art, 'hero', None)
    out = {'hero': hero} if hero else {}
    out.update({role: path for role, path in (getattr(art, 'sprites', None) or {}).items() if kinds.get(role) in KINDS})
    return {role: path for role, path in out.items() if path in art.files}


def check(art, reviewer_for=None, why_not: str = '') -> None:
    """Fill art.report['facing'] and mirror the pictures that face left. `reviewer_for(cells)` makes the reviewer, or is None (then `why_not` is the reason). Each picture is looked at once."""
    seen = (art.report.get('facing') or {}).get('roles', {})
    todo = [(role, path) for role, path in _characters(art).items()          # a role whose clips exist (a version being continued) is left as they were bought
            if not (art.motions or {}).get(role) and (seen.get(role) is None or seen[role]['sha256'] != hashlib.sha256(art.files[path][0]).hexdigest())]
    if not todo:
        return
    report = art.report.setdefault('facing', {'roles': {}})

    def not_checked(reason: str) -> None:
        report.update(status='not_checked', reason=reason[:300])
        for role, _path in todo:
            report['roles'].pop(role, None)
    if reviewer_for is None:
        return not_checked(why_not or 'no picture reviewer in this build')
    try:
        sheet = contact_sheet([art.files[path][0] for _role, path in todo])
        record = reviewer_for(len(todo)).review({'characters': sheet})
        if record.get('status') != 'REVIEWED':
            return not_checked(f"{record.get('status')}: {record.get('reason')}")
        for (role, path), row in zip(todo, record['findings']):
            data, mime = art.files[path]
            if row['way'] == 'left':
                art.unmirrored = {**getattr(art, 'unmirrored', {}), role: data}          # clips bought for this picture before it was turned are still found (game_motion.draw_videos)
                data = mirrored(data)
                art.files[path] = (data, mime)
                for image in art.report.get('images', []):
                    if image.get('path') == path:
                        image.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            report['roles'][role] = {'way': row['way'], 'mirrored': row['way'] == 'left', 'sha256': hashlib.sha256(data).hexdigest()}
        report.update(status='checked', reason=None, spent_usd=record.get('spent_usd'))
    except Exception as exc:        # noqa: BLE001 -- a look that could not run is a line in the report, never a failed build
        R.reraise_control_but_budget(exc)
        not_checked(f'{type(exc).__name__}: {str(exc)[:200]}')
