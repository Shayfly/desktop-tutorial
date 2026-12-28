#!/usr/bin/env python3
"""A TRIAL: can one Venice clip hold several actions of ONE character, cut cleanly into named motions? (The owner's idea, 2026-12-28: "הסוכן יודע
שהוא ביקש. פעולה ראשונה היא עמידת מוצא, פעולה שנייה היא אגרוף...".) Today each motion is its own 5 s clip. The price is per second, so a longer
clip saves nothing by itself: what can be saved is the number of actions per paid second. No game build calls this.

Plan A: one clip of 15 s with all the actions. Plan B: three clips of 5 s. The same drawn character for both. The clips are cut by
omni_prod/clip_actions.py and each cut goes through the game's own cutter (game_motion.make_motion).

Run by hand only, by .github/workflows/venice-clip-actions-sample.yml, started by the owner. Venice quotes every clip before anything is bought; with
the picture (Google, 1K, 0.0336 USD) and the optional name check the total may not pass 1.00 USD (list price of both plans: 0.90 + 0.0336 = 0.9336),
else nothing is bought at all. With both plans and no price for the 15 s clip, nothing is bought for A and B goes on. Each clip is bought ONCE: a lost or
refused answer is never sent again. A paid clip is given up only when Venice says it refunded it or answers the status request with 400, 404 or 422;
everything else is asked again until the wait ends (reading and downloading cost nothing). A re-run is refused and another start needs its own text. Keys are given to the paid step only. The paid clips are
written to VENICE_CLIPS_DIR as soon as they arrive, before anything is done with them. Exit 0 only when every clip that was bought arrived.

NOT verified by any live call before this trial: that the image-to-video id takes 15 s (15 s is documented for the text-to-video id only; this
repository asks 5 s of it). Venice's quote is asked first, so a refusal there costs nothing.
"""
from __future__ import annotations

import base64
import html
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib import request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod import clip_actions as CA  # noqa: E402
from omni_prod import game_motion as GM  # noqa: E402
from omni_prod.capabilities import CapabilityRequirement  # noqa: E402
from omni_prod.memory_adapters import MemoryArtifactStore  # noqa: E402
from omni_prod.providers import venice_video as VV  # noqa: E402
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider  # noqa: E402
from omni_prod.providers.venice import MAX_MEDIA_BYTES, VeniceBudget, VeniceClient, VeniceError  # noqa: E402
from omni_prod.secret_redaction import redact  # noqa: E402
from scripts.google_video_sample import ANOTHER, earlier_runs  # noqa: E402
from scripts.venice_sound_sample import NoRedirect  # noqa: E402

CAP_USD = Decimal('1.00')
CONFIRM = 'SPEND UP TO 1 USD'
WORKFLOW = 'venice-clip-actions-sample.yml'
PAID_STEP = 'PAID: the picture and the clips of one character'        # the step's name in the workflow; earlier_runs reads it
KEY, GOOGLE_KEY = 'VENICE_API_KEY1', 'GEMINI_API_KEY'
MODEL, RESOLUTION = VV.MODEL, VV.API_RESOLUTION
# every wait, so that the paid step ends inside its own timeout and the job keeps room for the upload (tests hold the sum to the workflow's numbers)
WAIT_S, POLL_S = 900, 10
QUOTE_TIMEOUT, QUEUE_TIMEOUT, READ_TIMEOUT = 30, 120, 60
FINAL_AT_RETRIEVE = (400, 404, 422)
MAX_FRAMES = 600              # 15 s of a clip, at up to 40 frames a second
MAX_PROMPT = VV.MAX_PROMPT_CHARS
PLANS = {'A': ('A',), 'B': ('B1', 'B2', 'B3'), 'both': ('A', 'B1', 'B2', 'B3')}
IMAGE_ENV = {'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336',          # the worker's own 1K request
             'OMNI_GOOGLE_IMAGE_PRICE_SOURCE': 'https://ai.google.dev/gemini-api/docs/pricing'}
PICTURE = ('A cartoon fighter of a 2D fighting game, drawn with thick clean outlines and flat colours: an athletic adult with short dark hair, a blue sleeveless '
           'jacket, black trousers with a copper stripe, hands wrapped in white cloth, black boots. An invented cartoon character: not a real person and not '
           'a character of any existing game, film or series. Seen exactly from the side and facing RIGHT, standing in a relaxed fighting stance, both fists '
           'up, knees slightly bent, feet apart. The whole body is in the middle of the wide picture and fills about 80 percent of its height, with wide empty '
           'margins left and right. The background is one flat, even, pure green (#00FF00) to all four edges: no floor, no ground line, no shadow, no '
           'reflection, no text, nothing green on the character.')

# (from, to, what): the times of the list of actions
STAND = 'stands completely still in the exact starting pose'
BACK = 'returns to the starting pose and holds it completely still'
PUNCH = 'one straight punch with the front arm to full extension'
KICK = 'one high front kick with the back leg to full extension'
SPECIAL = 'a special attack: a deep crouch, then a big rising uppercut with the arm straight up'
HIT = 'is hit by an unseen blow: head and chest jerk back, then recovers'
FALL = 'is knocked out by an unseen blow, falls on his back and stays lying still until the end'
WALK = 'walks forward in place (as on a treadmill), upright, slow steady steps'
RUN = 'without stopping, speeds up into a fast run in place, leaning forward, long quick strides, until the end'
CLIPS = {
    'A': {'seconds': 15, 'asked': ('punch', 'kick', 'special', 'hit', 'walk', 'run'), 'shots': (
        (0.0, 0.7, STAND), (0.7, 1.7, PUNCH), (1.7, 2.5, BACK), (2.5, 3.7, KICK), (3.7, 4.5, BACK), (4.5, 6.0, SPECIAL), (6.0, 6.8, BACK),
        (6.8, 8.0, HIT), (8.0, 8.8, BACK), (8.8, 11.3, WALK), (11.3, 15.0, RUN))},
    'B1': {'seconds': 5, 'asked': ('punch', 'kick'), 'shots': ((0.0, 0.6, STAND), (0.6, 1.6, PUNCH), (1.6, 2.4, BACK), (2.4, 3.9, KICK), (3.9, 5.0, BACK))},
    'B2': {'seconds': 5, 'asked': ('hit', 'fall'), 'shots': ((0.0, 0.6, STAND), (0.6, 1.8, HIT), (1.8, 2.6, BACK), (2.6, 5.0, FALL))},
    'B3': {'seconds': 5, 'asked': ('walk', 'run'), 'shots': ((0.0, 0.5, STAND), (0.5, 2.5, WALK), (2.5, 5.0, RUN))},
}
NAMES_HE = {'punch': 'אגרוף', 'kick': 'בעיטה', 'special': 'מכה מיוחדת', 'hit': 'ספיגת מכה', 'fall': 'נפילה', 'walk': 'הליכה', 'run': 'ריצה'}
GAME_NAMES = {'punch': 'strike-a', 'kick': 'strike-b'}          # the motion names of a game build; the others are already the same
TODAY_USD = VV.USD_PER_SECOND * VV.SECONDS          # one motion today: its own 5 s clip

# the optional look: the reviewer the owner approved for games (game_free.playtest_review.GAME_MODEL), one call, off by default
LOOK_MODEL = 'gemini-3.8-flash'
LOOK_URL = 'https://generativelanguage.googleapis.com/v1beta/openai'
LOOK_TOKENS = 2000
LOOK_WORDS = ('punch', 'kick', 'special', 'hit', 'fall', 'walk', 'run', 'stance', 'cannot_tell')
LOOK_SYSTEM = ('The picture is a table of moments of a cartoon fighter. Each row is one movement, its frames in time order from left to right; the row number '
               'is written at its left. Say for each row what the character does. Answer ONE JSON object and nothing else: {"rows": [{"row": 1, "action": '
               '"' + '|'.join(LOOK_WORDS) + '"}]}. "cannot_tell" whenever you are not sure.')


def prompt_of(name: str) -> str:
    clip = CLIPS[name]
    lines = '\n'.join(f'{a:g}-{z:g} s: {what}.' for a, z, what in clip['shots'])
    text = (f'One continuous {clip["seconds"]} second video of the character of the first picture, seen from the side, facing right all the time. The SAME character in every '
            'frame: the same face, outfit, proportions, drawing style, colours and lighting. The camera is locked: no pan, no zoom, no cut. The character stays on '
            'the same spot at the same size and the whole body stays inside the picture. The background stays flat pure green (0,255,0): no floor, no ground line, '
            'no shadow, no effects, no motion lines, no text. Nobody else: no hand, arm or leg of anyone else comes into the picture. No blood.\n'
            f'Do exactly these actions, in this order, at these times; add none, skip none, reorder none:\n{lines}\n'
            'Every return is exactly the pose of the first picture: be back in it quickly and keep it completely still until that time ends, at least half a second.')
    return text + '\nIn a single unbroken scene, no scene cuts. No text overlay on screen.'


def picture_requirement():
    return CapabilityRequirement('clip-actions-fighter', 'media.image.generate', 'the trial of several actions in one clip', True,
                                 constraints={'prompt': PICTURE, 'aspect_ratio': '16:9'})


def look_usd() -> Decimal:
    """The most the one look can cost: the price of 2027, one token a character, the gateway's bound for one picture, every output token."""
    from datetime import date
    from omni_prod.intelligence.prices import price_at
    row = price_at(LOOK_MODEL, date(2027, 1, 1))
    tokens = len(LOOK_SYSTEM) + 200 + 3000
    return ((Decimal(tokens) * row.input_per_million + Decimal(LOOK_TOKENS) * row.output_per_million) / Decimal(1_000_000)).quantize(Decimal('0.001'), rounding='ROUND_UP')


def look_call(key, sheet: bytes, urlopen=None) -> list:
    """One request, never repeated."""
    from omni_prod.model_gateway import ModelEndpoint, OpenAICompatibleGateway, parse_model_json
    gateway = OpenAICompatibleGateway(ModelEndpoint('clip-actions-look', LOOK_URL, LOOK_MODEL, api_key=key, external=True), urlopen=urlopen)
    raw = gateway._request_once(system=LOOK_SYSTEM, user='Name the movement of every row.', temperature=0, max_tokens=LOOK_TOKENS, images=(sheet,))
    data, diag = parse_model_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get('rows'), list):
        raise ValueError(f'the answer is not the table asked for ({diag.get("reason")})')
    return data['rows']


def any_mp4(urlopen):
    """`urlopen` for VeniceClient.media, which takes bytes only from a `video/*` answer: an MP4 sent under any other type is still the paid clip."""
    def send(req, timeout):
        opener = urlopen or (request.build_opener(NoRedirect()) if req.has_header('Authorization') else request.build_opener()).open
        with opener(req, timeout=timeout) as r:
            status, kind, raw = r.status, str(r.headers.get('Content-Type') or ''), r.read(MAX_MEDIA_BYTES + 1)
        answer = io.BytesIO(raw)
        answer.status, answer.headers = status, {'Content-Type': 'video/mp4' if raw[4:8] == b'ftyp' else kind}
        return answer
    return send


def quoted(status: int, data) -> tuple:
    """(price, '') of a quote's answer, or (None, its shape)."""
    if not isinstance(data, dict):
        return None, f'HTTP {status}, the answer is not an object'
    value = data.get('quote')
    if status == 200 and not isinstance(value, bool) and isinstance(value, (int, float, str)):
        try:
            usd = Decimal(str(value))
        except InvalidOperation:
            usd = None
        if usd is not None and usd.is_finite() and usd > 0:
            return usd, ''
    words = data.get('error') or data.get('message')
    shape = f'quote is {type(value).__name__} {value!r}'[:80] if 'quote' in data else f'no quote field, the fields are {sorted(data)[:8]}'
    return None, f'HTTP {status} {words}' if words else f'HTTP {status}, {shape}'


def mp4_of(pngs: list, fps: float) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        for i, data in enumerate(pngs):
            pathlib.Path(d, f'{i:04d}.png').write_bytes(data)
        out = pathlib.Path(d, 'o.mp4')
        subprocess.run([GM._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-framerate', f'{fps:.4f}', '-i', os.path.join(d, '%04d.png'), '-vf',
                        'pad=ceil(iw/2)*2:ceil(ih/2)*2', '-c:v', 'libx264', '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', str(out)],
                       check=True, capture_output=True, timeout=180)
        return out.read_bytes()


def sheet_of(rows: list) -> bytes:
    """A contact sheet: one row for each (label, frames), six moments of it."""
    from PIL import Image, ImageDraw
    w, h, side = 160, 90, 90
    sheet = Image.new('RGB', (side + 6 * w, max(1, len(rows)) * h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    for y, (label, pngs) in enumerate(rows):
        draw.text((6, y * h + 36), label, fill=(0, 0, 0))
        for x in range(6):
            with Image.open(io.BytesIO(pngs[round(x * (len(pngs) - 1) / 5)])) as im:
                cell = im.convert('RGB')
                cell.thumbnail((w, h))
                sheet.paste(cell, (side + x * w, y * h))
        draw.line((0, y * h, sheet.width, y * h), fill=(0, 0, 0))
    buf = io.BytesIO()
    sheet.save(buf, format='PNG')
    return buf.getvalue()


def cut(folder: pathlib.Path, name: str, mp4: bytes, clean) -> tuple[dict, list]:
    """One paid clip, split and cut. (its record, [(segment record, its frames)])"""
    pngs = GM.decode_frames(mp4, max_frames=MAX_FRAMES)
    split = CA.split(pngs, GM.probe_seconds(mp4), list(CLIPS[name]['asked']))
    record = {'asked': split.asked, 'found': len(split.segments), 'agrees': split.agrees, 'why': split.why, 'seconds': split.seconds, 'fps': split.fps,
              'holds': split.holds, 'drift_of_the_figure': split.drift, 'distance_from_the_start': split.to_start, 'segments': []}
    frames_of = []
    for i, s in enumerate(split.segments, 1):
        a, z = CA.cut_range(s, split.fps, len(pngs))
        part = pngs[a:z]
        stem = f'{name}-{i}-{s.name or "unnamed"}'
        seg = {'n': i, 'name': s.name, 'certain': s.certain, 'why': s.why, 'from_s': round(a / split.fps, 2), 'seconds': round(len(part) / split.fps, 2),
               'clean_start': s.clean_start, 'clean_end': s.clean_end, 'facing': s.facing, 'colour_drift': s.colour_drift, 'gait': s.gait,
               'mp4': f'{stem}.mp4', 'strip': None, 'game_clip': None, 'cutter': ''}
        data = mp4_of(part, split.fps)
        (folder / seg['mp4']).write_bytes(data)
        motion = GAME_NAMES.get(s.name, s.name) or f'unnamed-{i}'
        notes = []
        for loop in ((True, False) if motion in ('walk', 'run') else (False,)):
            try:
                made = GM.make_motion(data, role='fighter', motion=motion, loop=loop, in_place=motion in GM.IN_PLACE, clip=True)
            except Exception as exc:        # noqa: BLE001 -- a refusal of the cutter is a result of the trial, shown on the page
                notes.append(clean(f'{type(exc).__name__}: {exc}'))
                continue
            (folder / f'{stem}-strip.webp').write_bytes(made.strip)
            seg.update(strip=f'{stem}-strip.webp', frames=made.frames, play_fps=made.fps, fw=made.fw, fh=made.fh, loop=loop)
            if made.clip:
                (folder / f'{stem}-game.mp4').write_bytes(made.clip)
                seg['game_clip'] = f'{stem}-game.mp4'
            elif made.clip_missing:
                notes.append(clean(made.clip_missing))
            break
        seg['cutter'] = ' | '.join(notes)
        record['segments'].append(seg)
        frames_of.append((seg, part))
    if frames_of:
        (folder / f'{name}-sheet.png').write_bytes(sheet_of([(f'{name} #{s["n"]} {s["name"] or "?"}', p) for s, p in frames_of]))
    return record, frames_of


def rows_of(name: str, record: dict) -> list:
    """The table: one row for each action asked; when the count does not agree, the asked ones are unassigned and every movement found is listed."""
    if record.get('agrees'):
        return [{'clip': name, 'asked': a, 'segment': s} for a, s in zip(record['asked'], record['segments'])]
    return [{'clip': name, 'asked': a, 'segment': None} for a in record.get('asked', ())] + [{'clip': name, 'asked': None, 'segment': s} for s in record.get('segments', ())]


def prices(report: dict) -> dict:
    """USD per action that came out named and certain with a strip: the number the trial is about."""
    out = {}
    for plan, names in (('A', PLANS['A']), ('B', PLANS['B'])):
        clips = [report['clips'][n] for n in names if n in report['clips']]
        if not clips:
            continue
        paid = sum((Decimal(c['quoted_usd']) for c in clips if not c.get('not_charged')), Decimal('0'))
        good = sum(1 for c in clips for s in c.get('segments', ()) if s['name'] and s['certain'] and s['strip'])
        asked = sum(len(CLIPS[n]['asked']) for n in names)
        out[plan] = {'video_usd': str(paid), 'asked': asked, 'good': good, 'usd_per_good_action': str((paid / good).quantize(Decimal('0.001'))) if good else None,
                     'today_usd_per_action': str(TODAY_USD)}
    return out


def page(report: dict, folder: pathlib.Path) -> str:
    """One file that opens on a phone with no server: each whole clip once (played by hand), then its movements, looping."""
    def data(file, kind):
        return f'data:{kind};base64,' + base64.b64encode((folder / file).read_bytes()).decode()

    def video(file, label, play='autoplay '):
        return f'<figure><video src="{data(file, "video/mp4")}" {play}loop muted playsinline controls preload="metadata"></video><figcaption>{label}</figcaption></figure>'

    def yes(v):
        return '✓' if v else '✗'
    e = html.escape
    parts, table = [], []
    for name, why in report.get('skipped', {}).items():
        parts.append(f'<p class="bad">תוכנית {e(name)} ({CLIPS[name]["seconds"]} שניות) לא נקנתה ולא חויבה: Venice לא נתנה לה מחיר ({e(why)}). תוכנית B נקנתה כרגיל.</p>')
    skipped, parts = parts, []
    for name, c in report['clips'].items():
        title = f'סרטון {name} ({c["seconds_asked"]} שניות, {c["quoted_usd"]}$)' + (' (לא חויב)' if c.get('not_charged') else '')
        if not c.get('file'):
            parts.append(f'<h2>{e(title)}</h2><p class="bad">לא התקבל: {e(c.get("error", ""))}</p>')
            continue
        parts.append(f'<h2>{e(title)}</h2>' + video(c['file'], 'הסרטון השלם', ''))
        if c.get('error'):
            parts.append(f'<p class="bad">החיתוך נכשל: {e(c["error"])}</p>')
            continue
        if 'segments' not in c:          # arrived, not cut yet (the page is written as soon as a paid clip is saved)
            continue
        if not c['agrees']:
            parts.append(f'<p class="bad">נמצאו {c["found"]} תנועות והתבקשו {len(c["asked"])}: אף תנועה לא קיבלה שם.</p>')
        for s in c['segments']:
            label = NAMES_HE.get(s['name'], f'תנועה {s["n"]} (בלי שם)') + ('' if s['certain'] else ' (לא ודאי)')
            strip = (f'<canvas data-strip="{data(s["strip"], "image/webp")}" data-n="{s["frames"]}" data-fps="{s["play_fps"]}" data-w="{s["fw"]}" data-h="{s["fh"]}"></canvas>'
                     if s['strip'] else '<p class="bad">אין רצועה למשחק</p>')
            note = ''.join(f'<p class="bad">{e(t)}</p>' for t in (s['why'] if c.get('agrees') else '', s['cutter']) if t)
            parts.append(f'<section><h3>{e(label)}</h3>{video(s["mp4"], "התנועה")}{strip}{note}</section>')
        if c['segments']:
            parts.append(f'<img src="{data(f"{name}-sheet.png", "image/png")}" alt="">')
        good = sum(1 for s in c['segments'] if s['name'] and s['certain'] and s['strip'])
        each = f'{Decimal(c["quoted_usd"]) / good:.3f}$' if good else '-'
        for row in rows_of(name, c):
            s, asked = row['segment'], row['asked']
            if s is None:
                cells = [NAMES_HE[asked], 'לא שויך', '-', '-', '-', '-', '-']
            else:
                found = 'לפי הסדר' if s['name'] and s['certain'] else 'לא ודאי' if s['name'] else f'תנועה {s["n"]} בלי שם'
                cells = [NAMES_HE.get(asked, '-'), found, f'{yes(s["clean_start"])} / {yes(s["clean_end"])}', 'ימינה, כמו בהתחלה' if s['facing'] == 'as at the start' else 'אולי התהפך',
                         str(s['colour_drift']), str(s['seconds']), each if s['name'] and s['certain'] and s['strip'] else '-']
            table.append('<tr>' + ''.join(f'<td>{e(str(x))}</td>' for x in [name, *cells]) + '</tr>')
    totals = ''.join(f'<li>תוכנית {p}: {v["good"]} מתוך {v["asked"]} תנועות תקינות, וידאו {v["video_usd"]}$, '
                     f'{(v["usd_per_good_action"] + "$") if v["usd_per_good_action"] else "-"} לתנועה (היום {v["today_usd_per_action"]}$)</li>' for p, v in report['by_plan'].items())
    head = ''.join(f'<th>{h}</th>' for h in ('סרטון', 'התבקש', 'נמצא', 'התחלה / סוף נקיים', 'כיוון', 'סטיית צבע (0-255)', 'שניות', 'מחיר לתנועה'))
    look = f'<p>בדיקת שמות מול התמונה: {e(report["look"])}</p>'
    picture = f'<img class="fighter" src="{data("fighter.png", "image/png")}" alt="">' if (folder / 'fighter.png').exists() else ''
    script = ('<script>document.querySelectorAll("canvas[data-strip]").forEach(function(c){var n=+c.dataset.n,w=+c.dataset.w,h=+c.dataset.h,f=+c.dataset.fps,i=0,im=new Image();c.width=w;c.height=h;'
              'im.onload=function(){setInterval(function(){var x=c.getContext("2d");x.clearRect(0,0,w,h);x.drawImage(im,i*w,0,w,h,0,0,w,h);i=(i+1)%n},1000/f)};im.src=c.dataset.strip})</script>')
    return ('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>כמה תנועות בסרטון אחד</title>'
            '<style>body{font-family:sans-serif;margin:12px;background:#fff;color:#111}figure{margin:0 0 8px}video,img{max-width:100%;width:100%}'
            '.fighter{max-width:360px}canvas{background:#e6e6e6;max-width:100%}.bad{color:#b00;overflow-wrap:anywhere}.wide{overflow-x:auto}table{border-collapse:collapse;font-size:11px;width:100%}'
            'td,th{border:1px solid #999;padding:2px 3px}section{border-top:1px solid #ccc;margin-top:12px}</style>'
            f'<h1>כמה תנועות בסרטון אחד</h1><p>שם ניתן לתנועה לפי הסדר בלבד, ורק כשמספר התנועות מתאים. "לפי הסדר" אינו אומר שנבדק שזו באמת התנועה: תסתכלו.</p>'
            f'{"".join(skipped)}<ul>{totals}</ul><div class="wide"><table><tr>{head}</tr>{"".join(table)}</table></div>'
            f'<p>✗ בסוף ההליכה ובתחילת הריצה צפוי (תנועה אחת שנחתכה), וכך גם בסוף נפילה (לא חוזרים לעמידה).</p>{look}{picture}{"".join(parts)}'
            f'<p>הוצעו ונשלחו: {report["sent_quoted_usd"]}$ מתוך תקרה של {report["cap_usd"]}$</p>{script}</html>')


def apply_look(report: dict, frames_of: list, key: str, folder: pathlib.Path, urlopen, clean) -> None:
    named = [(n, s, p) for n, s, p in frames_of]
    if not named:
        report['look'] = 'לא נשאלה: אין תנועות'
        return
    sheet = sheet_of([(str(i), p) for i, (_n, _s, p) in enumerate(named, 1)])
    (folder / 'look-sheet.png').write_bytes(sheet)
    report['sent_quoted_usd'] = str(Decimal(report['sent_quoted_usd']) + look_usd())
    try:
        answers = {int(r['row']): str(r['action']) for r in look_call(key, sheet, urlopen)}
    except Exception as exc:        # noqa: BLE001 -- information only: the trial stands without it, and it is not asked again
        report['look'] = f'לא התקבלה: {clean(exc)}'
        return
    disagreed = 0
    for i, (_n, seg, _p) in enumerate(named, 1):
        seg['look'] = answers.get(i, 'cannot_tell')
        if seg['name'] and seg['look'] != seg['name']:          # it never renames: a name the look does not confirm is not certain
            disagreed += 1
            seg['certain'], seg['why'] = False, f'the reviewer saw {seg["look"]!r} where {seg["name"]!r} was asked'
    report['look'] = f'{len(named)} תנועות נשאלו, {disagreed} לא אושרו'


def run(env, *, urlopen=None, google_urlopen=None, look_urlopen=None, github=request.urlopen, sleep=time.sleep, clock=time.monotonic, out=print, check=False) -> int:
    """`check`: every refusal that needs no key, then stop (the workflow's step before the paid one, which gets no key)."""
    if (env.get('VENICE_CLIPS_CONFIRM') or '').strip() != CONFIRM:
        raise SystemExit(f'REFUSED: the confirmation text is {CONFIRM!r}; nothing was bought')
    plans = (env.get('VENICE_CLIPS_PLANS') or 'both').strip()
    if plans not in PLANS:
        raise SystemExit(f'REFUSED: plans must be one of {list(PLANS)}, not {plans!r}; nothing was bought')
    look_flag = (env.get('VENICE_CLIPS_LOOK') or 'no').strip()
    if look_flag not in ('no', 'yes'):
        raise SystemExit(f'REFUSED: the name check is yes or no, not {look_flag!r}; nothing was bought')
    if env.get('GITHUB_RUN_ATTEMPT', '1') != '1':
        raise SystemExit('REFUSED: a re-run would pay again; start a new run on purpose; nothing was bought')
    key, google_key = (str(env.get(k) or '').strip() for k in (KEY, GOOGLE_KEY))
    for name, value in ((KEY, key), (GOOGLE_KEY, google_key)):
        if not value:
            raise SystemExit(f'REFUSED: {name} is not set; nothing was bought')
    if (env.get('VENICE_CLIPS_ANOTHER_RUN') or '').strip() != ANOTHER and earlier_runs(env, github, workflow=WORKFLOW, paid_step=PAID_STEP):
        raise SystemExit(f'REFUSED: the trial already ran once; another run needs the owner and the text {ANOTHER!r}; nothing was bought')
    names = PLANS[plans]
    for name in names:
        if len(prompt_of(name)) > MAX_PROMPT:
            raise SystemExit(f'REFUSED: the description of clip {name} is over {MAX_PROMPT} characters; nothing was bought')
    GM._ffmpeg()          # without it no clip could be cut: refused before anything is bought
    if check:
        return 0

    def clean(text):          # one line: a line end in a provider's text could start a workflow command; no address: a download link opens the clip to anyone
        text = re.sub(r'[A-Za-z][A-Za-z0-9+.-]*://\S+', '[link]', str(text).replace(key, '[KEY]').replace(google_key, '[KEY]'))
        return ' '.join(redact(text).split())[:400]
    venice = VeniceClient({KEY: key}, budget=VeniceBudget(Decimal('0'), Decimal('0')))

    def call(method, path, body, timeout, auth=True):
        return venice.media(method, path, body, timeout=timeout, urlopen=any_mp4(urlopen), auth=auth)

    def said(data):          # the provider's own words only: its whole answer can hold a download link
        return (data.get('error') or data.get('message') or '') if isinstance(data, dict) else ''


    # ---- every price, before anything is bought ------------------------------------------------------------------------
    quotes, skipped = {}, {}
    for name in names:
        seconds = CLIPS[name]['seconds']
        try:
            status, data = call('POST', '/video/quote', {'model': MODEL, 'duration': f'{seconds}s', 'resolution': RESOLUTION}, QUOTE_TIMEOUT)
        except (OSError, HTTPException, VeniceError, ValueError) as exc:
            usd, why = None, f'no answer ({type(exc).__name__})'
        else:
            usd, why = quoted(status, data)
        if usd is not None:
            quotes[name] = usd
        elif name == 'A' and plans == 'both':          # the owner approved B as well: A is left out, nothing is bought for it
            skipped[name] = clean(why)
            out(f'::warning title=clip-actions A::Venice gave no price for the {seconds} s clip ({skipped[name]}): nothing is bought for plan A, plan B goes on')
        else:
            raise SystemExit(f'REFUSED: Venice gave no price for clip {name} ({seconds} s): {clean(why)}. Nothing was bought.'
                             + (' 15 s is not documented for this model: start again with plans=B.' if seconds == 15 else '')
                             + f' GitHub counts this start, so the next one needs {ANOTHER!r} in another_run.')
    names = tuple(n for n in names if n in quotes)
    cfg = {GOOGLE_KEY: google_key, **IMAGE_ENV, 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
    journal = MemorySubmissionJournal()
    journal.durable = True          # for this one process: nothing is resumed after it ends
    images = build_image_provider(cfg, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=google_urlopen)
    picture_usd = images.quote(picture_requirement()).maximum_cost_usd
    if picture_usd <= 0:
        raise SystemExit('REFUSED: the picture has no price; nothing was bought')
    check_usd = look_usd() if look_flag == 'yes' else Decimal('0')
    planned = sum(quotes.values(), Decimal('0')) + picture_usd + check_usd
    out(f'planned: clips {", ".join(f"{n}={u}" for n, u in quotes.items())} + picture {picture_usd} + name check {check_usd} = {planned} USD, cap {CAP_USD} USD')
    if planned > CAP_USD:
        raise SystemExit(f'REFUSED: {planned} USD is over the {CAP_USD} USD cap; nothing was bought')

    folder = pathlib.Path(env.get('VENICE_CLIPS_DIR') or 'venice-clip-actions')
    folder.mkdir(parents=True, exist_ok=True)
    report = {'plans': plans, 'model': MODEL, 'resolution': RESOLUTION, 'planned_usd': str(planned), 'cap_usd': str(CAP_USD), 'sent_quoted_usd': '0',
              'picture_usd': str(picture_usd), 'look': 'לא נדרשה (ברירת המחדל)', 'by_plan': {}, 'skipped': skipped,
              'clips': {n: {'seconds_asked': CLIPS[n]['seconds'], 'quoted_usd': str(quotes[n]), 'prompt': prompt_of(n), 'file': None} for n in names}}

    def save():
        report['by_plan'] = prices(report)
        (folder / 'sample.json').write_text(json.dumps(report, ensure_ascii=False, indent=1).replace(key, '[KEY]').replace(google_key, '[KEY]'), encoding='utf-8')
        (folder / 'index.html').write_text(page(report, folder).replace(key, '[KEY]').replace(google_key, '[KEY]'), encoding='utf-8')

    def fail(name, reason):
        report['clips'][name]['error'] = clean(reason)
        out(f'::error title=clip-actions {name}::{clean(reason)}')
        save()

    def spend(usd):          # counted before it is sent: an answer that is lost may have been paid for
        report['sent_quoted_usd'] = str(Decimal(report['sent_quoted_usd']) + usd)

    # ---- the picture ---------------------------------------------------------------------------------------------------
    spend(picture_usd)
    try:
        payload = images.collect(images.submit(picture_requirement(), idempotency_key='clip-actions/fighter')).payloads[0]
        (folder / f'fighter-as-drawn.{payload.mime_type.rpartition("/")[2]}').write_bytes(payload.data)
        from omni_prod import game_studio_art as GA
        cutout = GA.key_pose(payload.data, payload.data)
        (folder / 'fighter.png').write_bytes(cutout)
        first = GM._on_green(cutout)
    except Exception as exc:        # noqa: BLE001 -- with no picture no clip is bought
        for name in names:
            report['clips'][name].update(error=f'no clip was asked: the picture was not made ({clean(exc)})', not_charged=True)
        save()
        out(f'::error title=clip-actions picture::{clean(exc)}')
        return 1
    (folder / 'first-frame.png').write_bytes(first)
    save()

    # ---- the clips, each bought once ------------------------------------------------------------------------------------
    waiting = {}
    for name in names:
        body = {'model': MODEL, 'prompt': prompt_of(name), 'duration': f'{CLIPS[name]["seconds"]}s', 'resolution': RESOLUTION,
                'image_url': 'data:image/png;base64,' + base64.b64encode(first).decode()}
        spend(quotes[name])
        try:
            status, data = call('POST', '/video/queue', body, QUEUE_TIMEOUT)          # ONCE
        except (OSError, HTTPException, VeniceError, ValueError) as exc:
            fail(name, f'the request did not complete ({type(exc).__name__}): it may have been paid for and it is not sent again')
            continue
        queue_id = data.get('queue_id') if isinstance(data, dict) else None
        if status != 200 or not queue_id:
            if status in VV.REFUSED_AT_QUEUE:          # rejected before a job existed
                report['clips'][name]['not_charged'] = True
            fail(name, f'not queued, and not sent again: HTTP {status} {said(data)}')
            continue
        waiting[name] = (str(queue_id), data.get('download_url'))
        report['clips'][name]['queue_id'] = str(queue_id)
        save()          # at once: the id is what a paid clip is collected with
    end, last = clock() + WAIT_S, {}
    while waiting and clock() < end:
        for name, (queue_id, link) in list(waiting.items()):
            if clock() >= end:
                break
            try:          # reading a status and downloading cost nothing: whatever goes wrong is asked again until the time ends
                status, data = call('POST', '/video/retrieve', {'model': MODEL, 'queue_id': queue_id}, READ_TIMEOUT)
                if isinstance(data, dict) and ('credits_refunded' in data or status in FINAL_AT_RETRIEVE):
                    if data.get('credits_refunded') is True:
                        report['clips'][name]['not_charged'] = True
                    fail(name, f'Venice gave the clip up: HTTP {status} {said(data)} credits_refunded={data.get("credits_refunded")} (queue_id {queue_id})')
                    del waiting[name]
                    continue
                last[name] = f'HTTP {status} {data.get("status") or said(data)}' if isinstance(data, dict) else f'HTTP {status}'
                if isinstance(data, dict) and data.get('status') == 'COMPLETED' and link:
                    status, data = call('GET', link, None, READ_TIMEOUT, auth=False)
                    last[name] = f'the download gave HTTP {status}'
            except (OSError, HTTPException, VeniceError, ValueError) as exc:
                last[name] = f'{type(exc).__name__}'
                continue
            if status == 200 and isinstance(data, bytes) and data:
                report['clips'][name]['file'] = f'{name}.mp4'
                (folder / f'{name}.mp4').write_bytes(data)
                out(f'::notice title=clip-actions {name}::arrived, {len(data)} bytes')
                save()
                del waiting[name]
        if waiting:
            sleep(POLL_S)
    for name, (queue_id, _link) in waiting.items():
        fail(name, f'not ready after {WAIT_S} seconds, the last answer: {last.get(name, "none")}; it may have been paid for (queue_id {queue_id})')

    # ---- what came, cut -------------------------------------------------------------------------------------------------
    frames_of = []
    for name, clip in report['clips'].items():
        if not clip['file']:
            continue
        try:
            record, got = cut(folder, name, (folder / clip['file']).read_bytes(), clean)
        except Exception as exc:        # noqa: BLE001 -- the paid clip is saved; why it could not be cut is the result
            fail(name, f'{type(exc).__name__}: {exc}')
            continue
        clip.update(record)
        frames_of += [(name, seg, part) for seg, part in got]
        out(f'::notice title=clip-actions {name}::{record["found"]} movements found, {len(record["asked"])} asked, '
            f'{"named by order" if record["agrees"] else "NONE named"}')
        save()
    if look_flag == 'yes':
        apply_look(report, frames_of, google_key, folder, look_urlopen, clean)
    save()
    for plan, v in report['by_plan'].items():
        out(f'::notice title=clip-actions plan {plan}::{v["good"]}/{v["asked"]} good actions, {v["video_usd"]} USD of video, {v["usd_per_good_action"] or "-"} USD each')
    return 0 if all(c['file'] for c in report['clips'].values()) else 1


if __name__ == '__main__':
    ENV = dict(os.environ)
    if '--check' in sys.argv[1:]:          # this step gets only whether the keys are there, never the keys
        for name in (KEY, GOOGLE_KEY):
            ENV[name] = 'present' if ENV.get(name + '_IS_SET') == 'true' else ''
        raise SystemExit(run(ENV, check=True))
    raise SystemExit(run(ENV))
