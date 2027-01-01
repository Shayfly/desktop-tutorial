"""The kit and a game's code -> one self-contained HTML page. No network, no other file: it opens from a file, a preview or a
deployment the same way, on a phone and on a computer. The game's code goes in its own script block after the kit's."""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

from ..game_layers import check as check_layers
from ..game_roster import STRIKES
from .guard import MAX_CODE_CHARS, check_code
from . import packs as PK

KIT_FILES = ('art.js', 'physics.js', 'save.js', 'studio.js')       # in this order: studio.js reads what the others put on window
STUDIO = '\n'.join(Path(__file__).with_name(n).read_text(encoding='utf-8') for n in KIT_FILES)
ROSTER_KIT = Path(__file__).with_name('roster.js').read_text(encoding='utf-8')      # the choosing screen of a fighting game (game_roster): only a page whose art has a roster carries it
ROSTER_BLOCK = f'<script>{ROSTER_KIT}</script>\n'
if '</script' in (STUDIO + ROSTER_KIT).lower() or '<!--' in STUDIO + ROSTER_KIT:
    raise RuntimeError('the kit holds a script-closing tag or a comment opener: the page would swallow itself')

CSS = """
*{box-sizing:border-box}html,body{margin:0;height:100%;overflow:hidden;background:#05070d;touch-action:none;-webkit-user-select:none;user-select:none;
-webkit-tap-highlight-color:transparent;font-family:system-ui,-apple-system,"Segoe UI",Arial,sans-serif;color:#fff}
#game{display:block;position:fixed;left:0;top:0;width:100vw;height:100vh;touch-action:none}
button,.chip,.tb{touch-action:none;-webkit-touch-callout:none}
#screen{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;padding:24px;text-align:center;
background:radial-gradient(ellipse at 50% 40%,rgba(10,14,30,.55),rgba(3,5,12,.88));backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
#screen[hidden]{display:none}
#screen-title{margin:0;font-size:clamp(30px,7vw,64px);line-height:1.05;font-weight:800;letter-spacing:-.01em;
background:linear-gradient(180deg,#fff,#ffd166);-webkit-background-clip:text;background-clip:text;color:transparent;text-shadow:0 6px 30px rgba(255,209,102,.25)}
#screen-text{margin:0;font-size:clamp(17px,2.8vw,24px);max-width:38ch;line-height:1.5;opacity:.92}
#screen-stats{display:flex;gap:14px;flex-wrap:wrap;justify-content:center}
.stat{display:flex;flex-direction:column;gap:2px;min-width:92px;padding:10px 16px;border-radius:14px;background:rgba(255,255,255,.09);border:1px solid rgba(255,255,255,.14)}
.stat span{font-size:13px;opacity:.7}.stat b{font-size:26px}
#screen-btn{font:inherit;font-size:22px;font-weight:800;min-width:200px;min-height:60px;border:0;border-radius:18px;padding:0 34px;cursor:pointer;color:#0b1020;
background:linear-gradient(180deg,#fff,#ffd166);box-shadow:0 10px 30px rgba(255,209,102,.35),inset 0 -3px 0 rgba(0,0,0,.12);transition:transform .12s}
body.rot .padside:not(.right)~.padside.right{flex-direction:row}
@media (max-height:480px){body.rot .padside.dpad~.padside.right{flex-direction:column-reverse}}
body.rot #touch{padding:14px max(16px,env(safe-area-inset-bottom)) max(18px,env(safe-area-inset-left)) max(16px,env(safe-area-inset-top))}
#screen-btn:active{transform:scale(.96)}#screen-btn:focus-visible{outline:4px solid #fff;outline-offset:4px}
.chip{position:fixed;top:max(10px,env(safe-area-inset-top));width:48px;height:48px;border-radius:50%;border:1px solid rgba(255,255,255,.3);background:rgba(6,10,22,.72);
color:#fff;line-height:0;display:grid;place-items:center;padding:0;backdrop-filter:blur(4px);cursor:pointer}.chip svg{display:block}
#screen-progress{margin:0;font-size:clamp(15px,2.4vw,19px);font-weight:700;padding:6px 14px;border-radius:12px;background:rgba(255,255,255,.09);border:1px solid rgba(255,255,255,.14)}
#screen-progress[hidden]{display:none}
.padside.right.many{display:grid;grid-template-columns:repeat(2,auto);gap:12px}.padside.right.many .tb.act{width:60px;height:60px;font-size:18px;padding:0}      /* three and four action buttons: a block of two columns under the right thumb */
@media (max-width:480px){body:not(.rot) .padside.right.many{gap:8px}body:not(.rot) .padside.right.many .tb.act{width:52px;height:52px;font-size:15px}
body:not(.rot) #touch.many .padside.dpad{grid-template-columns:repeat(3,60px);grid-template-rows:60px 60px}body:not(.rot) #touch.many .padside.dpad .tb{width:60px;height:60px}}      /* a phone 360 px wide held upright holds a cross and the block side by side */
html[dir=rtl] #mute{left:max(10px,env(safe-area-inset-left))}html[dir=rtl] #pausebtn{left:calc(max(10px,env(safe-area-inset-left)) + 58px)}
html[dir=ltr] #mute{right:max(10px,env(safe-area-inset-right))}html[dir=ltr] #pausebtn{right:calc(max(10px,env(safe-area-inset-right)) + 58px)}
body.rot .chip{top:max(10px,env(safe-area-inset-right))}
html[dir=rtl] body.rot #mute{left:max(10px,env(safe-area-inset-top))}html[dir=rtl] body.rot #pausebtn{left:calc(max(10px,env(safe-area-inset-top)) + 58px)}
html[dir=ltr] body.rot #mute{right:max(10px,env(safe-area-inset-bottom))}html[dir=ltr] body.rot #pausebtn{right:calc(max(10px,env(safe-area-inset-bottom)) + 58px)}
#touch{position:fixed;inset:auto 0 0 0;display:flex;justify-content:space-between;align-items:flex-end;pointer-events:none;direction:ltr;
padding:14px max(16px,env(safe-area-inset-right)) max(18px,env(safe-area-inset-bottom)) max(16px,env(safe-area-inset-left))}
#touch[hidden]{display:none}.padside{display:flex;gap:14px}
.padside.right{margin-left:auto}      /* the buttons stay on the right when there is no left side (a joystick is its own element): space-between would put a lone side on the LEFT, on top of the joystick */
@media (max-width:480px){.padside:not(.right)~.padside.right{flex-direction:column-reverse;align-items:flex-end}}      /* two action buttons beside direction buttons do not fit side by side on a phone held upright: stacked */
.padside.dpad{display:grid;grid-template-columns:repeat(3,72px);grid-template-rows:72px 72px;gap:6px}.d-up{grid-area:1/2}.d-left{grid-area:2/1}.d-down{grid-area:2/2}.d-right{grid-area:2/3}
.tb{pointer-events:auto;width:72px;height:72px;border-radius:50%;border:1.5px solid rgba(255,255,255,.32);color:#fff;font-size:28px;line-height:1;
background:linear-gradient(180deg,rgba(255,255,255,.14),rgba(255,255,255,.02) 55%),rgba(10,14,30,.62);box-shadow:inset 0 1px 0 rgba(255,255,255,.3),0 6px 16px rgba(0,0,0,.28);
touch-action:none;backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
.tb.act{width:88px;height:88px;background:linear-gradient(180deg,rgba(255,236,170,.3),rgba(255,209,102,.06) 60%),rgba(40,30,8,.62);border-color:rgba(255,214,120,.75);font-weight:800;text-shadow:0 1px 4px rgba(0,0,0,.55)}.tb{position:relative}
.tb.dir{font-size:0;color:transparent}      /* an arrow is a drawn chevron, never a text glyph: the glyph is a different picture on every phone (the same reason as the icons) */
.tb.dir::before{content:"";position:absolute;left:50%;top:50%;width:30px;height:30px;margin:-15px 0 0 -15px;background:#fff;
clip-path:polygon(64% 14%,80% 30%,56% 50%,80% 70%,64% 86%,20% 50%)}
/* by the button's own aria-label (a 'lr' pad has no d-left / d-right class, a dpad has both: the label is the one thing both lay out) */
.tb.dir[aria-label=right]::before{transform:rotate(180deg)}.tb.dir[aria-label=up]::before{transform:rotate(90deg)}.tb.dir[aria-label=down]::before{transform:rotate(-90deg)}
.tb .ring{position:absolute;inset:-6px;width:calc(100% + 12px);height:calc(100% + 12px);transform:rotate(-90deg);pointer-events:none;fill:none;stroke-width:6;stroke-linecap:round}
.tb .ring .track{stroke:rgba(255,255,255,.18)}.tb .ring .fill{stroke:#ffd166}.tb.on{background:rgba(255,255,255,.35);transform:scale(.94)}
.stick{position:fixed;width:112px;height:112px;border-radius:50%;border:1.5px solid rgba(255,255,255,.32);background:radial-gradient(circle at 50% 40%,rgba(30,36,56,.68),rgba(10,14,30,.76) 70%);box-shadow:inset 0 2px 10px rgba(0,0,0,.22);pointer-events:none}
.stick.rest{left:calc(max(16px,env(safe-area-inset-left)) + 12px);top:auto;bottom:calc(max(18px,env(safe-area-inset-bottom)) + 12px);opacity:.9}.stick[hidden]{display:none}body.rot .stick.rest{left:calc(max(16px,env(safe-area-inset-top)) + 12px);bottom:calc(max(18px,env(safe-area-inset-left)) + 12px)}.knob{position:absolute;left:30px;top:30px;width:52px;height:52px;border-radius:50%;background:radial-gradient(circle at 40% 32%,rgba(255,255,255,.85),rgba(255,255,255,.45));box-shadow:0 3px 10px rgba(0,0,0,.3)}
"""


# PHONE PLAY (OMNI_GAME_PHONE_PLAY, flag.py; the owner 2026-12-23): only a page of such a build carries this block and this style. The kit (studio.js, PHONE) reads window.__phone.
PHONE_CSS = """
.tb.act{width:60px;height:60px;font-size:20px}.padside.right{gap:12px}.tb .ring{inset:-5px;width:calc(100% + 10px);height:calc(100% + 10px)}
.stick::before,.stick.axis-xy::after{content:"";position:absolute;inset:5px;background:rgba(255,255,255,.6);clip-path:polygon(0 50%,9% 42%,9% 58%,0 50%,100% 50%,91% 42%,91% 58%,100% 50%)}
.stick.axis-xy::after{transform:rotate(90deg)}.stick.no-down::after{clip-path:polygon(0 50%,9% 42%,9% 58%)}.stick.no-up::after{clip-path:polygon(100% 50%,91% 42%,91% 58%)}.stick.no-up.no-down::after{display:none}.stick.axis-x{height:72px;border-radius:36px}.stick.axis-x .knob{top:9px}
.stick.axis-x::before{clip-path:polygon(0 50%,9% 36%,9% 64%,0 50%,100% 50%,91% 36%,91% 64%,100% 50%)}
"""
PHONE_MARK = '<script>window.__phone = true;</script>\n'       # what says a stored page was built with phone play: the style beside it may change from one kit to the next
PHONE_BLOCK = f'<style>{PHONE_CSS}</style>\n{PHONE_MARK}'
BUTTONS_MARK = '<script>window.__ownMotions = true;</script>\n'       # OMNI_GAME_BUTTONS (flag.buttons_enabled): no strike plays in another's place, and the kit records what each press asks


# The wall of the page itself: the page may run its own inline script and style and show its own pictures, and nothing else. No network of any
# kind, no frames, no forms, no objects. A game that reaches past the guard's text check still meets this (the browser enforces it).
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'none'; "
       "media-src 'none'; font-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
PHOTO_PATH = re.compile(r'^assets/148ai-[a-z]+-?[0-9]*\.(png|jpg|webp)$')


ART_PATH = re.compile(r'^assets/148ai-(hero|stage)-[0-9]+\.(png|jpg|webp)$')
SPRITE_PATH = re.compile(r'assets/148ai-sprite-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)\.png')      # fullmatch: no trailing newline


MOTION_PATH = re.compile(r'^assets/148ai-motion-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)-(idle|walk|strike-a|strike-b|jump|hit|win|attack|special|fall|block|run|crouch|get-up|move-[a-z]{2,16})\.webp$')

LIVE_PATH = re.compile(r'^assets/148ai-live-[0-9]+\.mp4$')
CLIP_PATH = re.compile(r'^assets/148ai-clip-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)-(idle|walk|strike-a|strike-b|jump|hit|win|attack|special|fall|block|run|crouch|get-up|move-[a-z]{2,16})\.mp4$')


def _clip_ok(d, role: str, motion: str, roster) -> bool:
    """A motion's `clip` (game_motion.cut_clip): its own role and motion (a fighter's refused strike may play his other one), a box of four numbers and a length."""
    if not (isinstance(d, dict) and set(d) == {'path', 'box', 's'} and isinstance(d['path'], str)):
        return False
    m, num = CLIP_PATH.match(d['path']), lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and -10 < v < 10
    return bool(m and m[1] == role and (m[2] == motion or m[2].startswith('move-') and motion.startswith('move-') or roster is not None and {m[2], motion} <= set(STRIKES)) and isinstance(d['box'], list) and len(d['box']) == 4
                and all(num(v) for v in d['box']) and d['box'][2] > 0 and d['box'][3] > 0 and num(d['s']) and d['s'] > 0)


def _check_video_art(art: dict) -> None:
    """art['motions'] is {role: {motion: {path, frames, fw, fh, fps, loop, src_h}}} (the files of game_motion.draw_videos) and art['live'] a list with a video path or None per stage."""
    motions, live = art.get('motions') or {}, art.get('live') or []
    if art.get('video_on') not in (None, True):
        raise ValueError('art video_on is true: the build asked for Google video (its absence means it did not)')
    if not isinstance(motions, dict) or not isinstance(live, list):
        raise ValueError('art motions are {role: {motion: {...}}} and art live is a list of video paths')
    moves = art.get('moves', [])
    if not (isinstance(moves, list) and all(isinstance(x, str) and re.fullmatch(r'[a-z]{2,16}', x) for x in moves)):
        raise ValueError(f'art moves is a list of one-word move names, not {moves!r}')
    planned = art.get('planned', [])          # the roles whose videos follow a motion plan (game_motion_plan)
    if not (isinstance(planned, list) and all(isinstance(x, str) and SPRITE_PATH.fullmatch(f'assets/148ai-sprite-{x}.png') for x in planned)):
        raise ValueError(f'art planned is a list of roles, not {planned!r}')
    ui = art.get('ui')
    if ui is not None and not (isinstance(ui, dict) and set(ui) == {'panel', 'bar'} and all(_frame(n, d) for n, d in ui.items())):
        raise ValueError(f'art ui is the two frames of game_parts, {{panel, bar: {{path: assets/148ai-ui-<part>.png, w, h, window: [x, y, w, h] inside it, r}}}}, not {ui!r}')
    roster = art.get('roster')
    gone = art.get('roster_gone', [])
    if not (isinstance(gone, list) and all(isinstance(x, str) and SPRITE_PATH.fullmatch(f'assets/148ai-sprite-{x}.png') for x in gone) and not set(gone) & set(roster or ())):
        raise ValueError(f'art roster_gone is the list of the fighters whose picture did not come, none of them on the roster, not {gone!r}')
    if roster is not None and not (isinstance(roster, list) and all(isinstance(x, str) and SPRITE_PATH.fullmatch(f'assets/148ai-sprite-{x}.png') for x in roster) and len(set(roster)) == len(roster)):
        raise ValueError(f'art roster is the list of the fighters\' roles, each once, not {roster!r}')
    for role, by in motions.items():
        if not isinstance(by, dict):
            raise ValueError(f'art motions of {role!r} are {{motion: {{...}}}}')
        for motion, d in by.items():
            if isinstance(d, dict) and 'stride' in d:          # games plan 2ב: the ground one cycle of a walk or a run covers, in standing heights (game_motion.strip_stride)
                if motion not in ('walk', 'run') or isinstance(d['stride'], bool) or not isinstance(d['stride'], (int, float)) or not 0.3 <= d['stride'] <= 3.0:
                    raise ValueError(f'a motion stride is a number from 0.3 to 3.0 of the standing height, on a walk or a run only, not {role!r} {motion!r}: {d["stride"]!r}')
                d = {k: v for k, v in d.items() if k != 'stride'}          # the rest is checked as before
            m = MOTION_PATH.match(d.get('path', '') if isinstance(d, dict) else '')
            ok = isinstance(d, dict) and set(d) - {'hit', 'ax', 'ref_h', 'pp', 'clip'} == {'path', 'frames', 'fw', 'fh', 'fps', 'loop', 'src_h'} and m and m[1] == role and (m[2] == motion or m[2].startswith('move-') and motion.startswith('move-') or roster is not None and {m[2], motion} <= set(STRIKES))      # a renamed move plays the clip of its old name (game_moves.aliased); a fighter's refused strike may play his other strike (game_motion.AFTER_REFUSAL)
            nums = ok and all(isinstance(d[k], int) and not isinstance(d[k], bool) and d[k] > 0 for k in ('frames', 'fw', 'fh', 'fps', 'src_h')) and isinstance(d['loop'], bool) and (d.get('ax') is None or (isinstance(d['ax'], (int, float)) and not isinstance(d['ax'], bool) and 0 <= d['ax'] <= 1)) and (d.get('clip') is None or _clip_ok(d['clip'], role, motion, roster)) and (d.get('pp') is None or d['pp'] is True) and (d.get('ref_h') is None or (isinstance(d['ref_h'], int) and not isinstance(d['ref_h'], bool) and d['ref_h'] > 0)) and (d.get('hit') is None or (isinstance(d['hit'], int) and not isinstance(d['hit'], bool) and 0 <= d['hit'] < d['frames']))
            if not nums:
                raise ValueError(f'a generated motion is {{path: assets/148ai-motion-<role>-<motion>.webp of its own role and motion, frames, fw, fh, fps, src_h: whole numbers, loop: true|false}}, not {role!r} {motion!r}: {d!r}')
    for n, p in enumerate(live):
        if p is not None and not (isinstance(p, str) and LIVE_PATH.match(p)):
            raise ValueError(f'a live background is a file assets/148ai-live-<n>.mp4 (or null for a stage with none), not {p!r} at stage {n}')


def _frame(name: str, d) -> bool:
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
    if not (isinstance(d, dict) and set(d) == {'path', 'w', 'h', 'window', 'r'} and d['path'] == f'assets/148ai-ui-{name}.png' and isinstance(d['window'], list) and len(d['window']) == 4
            and all(whole(v) for v in (d['w'], d['h'], d['r'], *d['window']))):
        return False
    x, y, w, h = d['window']
    return min(x, y, w, h) > 0 and x + w < d['w'] and y + h < d['h'] and 2 * d['r'] <= min(w, h) + 1


def build_page(code: str, *, title: str, lang: str, photos: tuple = (), art: dict | None = None, max_chars: int = MAX_CODE_CHARS, phone: bool = False, buttons: bool = False) -> str:
    """The page for a game's code; raises ValueError listing the guard's findings when the code may not be played.
    `photos` are the repository paths of the customer's pictures (assets/148ai-photo-1.jpg); the kit loads them as g.photo(i).
    `phone`: phone play is on for this build (flag.phone_play_enabled); without it the page has nothing of it."""
    art = art or {}
    video = {k: art[k] for k in ('motions', 'live', 'video_on', 'moves', 'planned', 'roster', 'roster_gone', 'ui') if k in art}          # Google's videos (game_motion): checked by their own rules below, the rest of the art by the keys it always had
    layers = art.get('layers')          # the depth layers of the stages (game_layers), checked by their own rules
    packs = art.get('packs')            # added stages as data files (packs.py, OMNI_GAME_CONTINUE): only a continued game has the key
    art = {k: v for k, v in art.items() if k not in ('layers', 'packs')}
    art = {k: v for k, v in art.items() if k not in video}
    if set(art) - {'hero', 'stages', 'sprites', 'kinds', 'sheets', 'walk'}:
        raise ValueError(f'art has only hero, stages, sprites, kinds, sheets and walk, not {sorted(set(art) - {"hero", "stages", "sprites", "kinds", "sheets", "walk"})}')
    _check_video_art(video)
    if layers is not None:
        check_layers(layers, stages=len(art.get('stages') or ()))
        video['layers'] = layers
    walk = [] if art.get('walk') is None else art['walk']
    if not isinstance(walk, list) or len(walk) > len(art.get('stages') or ()):
        raise ValueError('art walk is a list with one entry per stage at most: null, or {walk_top, walk_bottom}')
    for w in walk:
        if w is not None and not (isinstance(w, dict) and set(w) == {'walk_top', 'walk_bottom'} and all(isinstance(w[k], (int, float)) and not isinstance(w[k], bool) for k in w)
                                  and 0 <= w['walk_top'] < w['walk_bottom'] <= 1):
            raise ValueError(f'art walk entries are null or {{walk_top, walk_bottom}} with 0 <= walk_top < walk_bottom <= 1, not {w!r}')
    sheets = art.get('sheets') or {}
    if not isinstance(sheets, dict):
        raise ValueError('art sheets are {role: {action: [four paths]}}')
    for role, by_action in sheets.items():
        if not isinstance(by_action, dict):
            raise ValueError('art sheets are {role: {action: [four paths]}}')
        for action, paths in by_action.items():
            want = [f'assets/148ai-sheet-{role}-{action}-{i}.png' for i in range(4)]
            if action not in ('walk', 'action') or paths != want:
                raise ValueError(f'a generated sheet is the four files assets/148ai-sheet-<role>-<walk|action>-<0..3>.png of its own role, not {role!r} {action!r}: {paths!r}')
    kinds = art.get('kinds') or {}
    if not isinstance(kinds, dict) or any(not isinstance(r, str) or not isinstance(k, str) for r, k in kinds.items()):
        raise ValueError('art kinds are {role: kind}: the kind of every role the build decided, a picture or not')
    for p in ([art['hero']] if art.get('hero') else []) + list(art.get('stages') or ()):
        if not ART_PATH.match(p):
            raise ValueError(f'generated art is a file under assets/ named 148ai-hero-<n> or 148ai-stage-<n>, not {p!r}')
    sprites = art.get('sprites') or {}
    if not isinstance(sprites, dict):
        raise ValueError('art sprites are {role: path}')
    for role, p in sprites.items():
        m = SPRITE_PATH.fullmatch(p if isinstance(p, str) else '')
        if not m or m.group(1) != role:
            raise ValueError(f'a generated sprite is the file assets/148ai-sprite-<role>.png of its own role, not {role!r}: {p!r}')
    for p in photos:
        if not PHOTO_PATH.match(p):
            raise ValueError(f'a photo is a file under assets/ named 148ai-<kind>-<n>.<png|jpg|webp>, not {p!r}')
    if lang not in ('he', 'ar', 'en'):
        raise ValueError(f'lang must be he, ar or en, not {lang!r}')
    problems = check_code(code) if max_chars == MAX_CODE_CHARS else check_code(code, max_chars)      # the default ceiling is called as before (the browser tests replace check_code with a one-argument function)
    if problems:
        raise ValueError('the game code is refused: ' + '; '.join(problems))
    direction = 'ltr' if lang == 'en' else 'rtl'
    t = html.escape(title)
    CSP = globals()['CSP']                      # the page's own policy: the same as the module's, and with live background videos only, its media wall opens to the page's own files (nothing else)
    if any(video.get('live') or ()):
        CSP = CSP.replace("media-src 'none'", "media-src 'self'")
    if any(d.get('clip') for by in (video.get('motions') or {}).values() for d in by.values()):      # the motion clips are the page's own files too
        CSP = CSP.replace("media-src 'none'", "media-src 'self'")
    if packs is not None:          # its pack files are scripts of its own address
        CSP = CSP.replace("script-src 'unsafe-inline'", "script-src 'unsafe-inline' 'self'")
    return (
        '<!doctype html>\n'
        f'<html lang="{lang}" dir="{direction}">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">\n'
        f'<title>{t}</title>\n<style>{CSS}</style>\n</head>\n<body>\n'
        f'<canvas id="game" role="img" aria-label="{t}"></canvas>\n<div id="ui"></div>\n'
        '<div id="screen" role="dialog" aria-live="polite"><h1 id="screen-title"></h1><p id="screen-text"></p><p id="screen-progress" hidden></p><div id="screen-stats"></div>'
        '<button id="screen-btn" type="button"></button></div>\n'
        '<button id="mute" class="chip" type="button"></button><button id="pausebtn" class="chip" type="button"></button>\n'      # the kit draws their icons (studio.js ICONS): no emoji
        '<div id="touch" hidden></div>\n'
        + (PHONE_BLOCK if phone else '')
        + (BUTTONS_MARK if buttons else '')
        + (f'<script>window.__photos = {json.dumps(list(photos))};</script>\n' if photos else '')
        + (f'<script>window.__art = {json.dumps({k: v for k, v in {**art, **video}.items() if v})};</script>\n' if any({**art, **video}.values()) else '') +
        (ROSTER_BLOCK if video.get('roster') else '') +
        (PK.block(packs) if packs is not None else '') +
        f'<script>{STUDIO}</script>\n<script>\n{code}\n</script>\n</body>\n</html>\n')


KIT_RECORD = 'kit_sha256'          # .omni/design.json: the digest of the kit the page was assembled with, written by whatever assembles it


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def kit_record(*, roster: bool) -> dict:
    """The digests of the kit that build_page puts into a page now. Taken from the kit's own text, never from a page."""
    return {'studio': _digest(STUDIO), **({'roster': _digest(ROSTER_KIT)} if roster else {})}


def with_kit_record(notes: dict, *, roster: bool) -> dict:
    """.omni/design.json's record with today's kit digest, where the builder itself writes it (before generated_art): a stored version is
    compared byte for byte with what the builder writes from it (collect_videos), so the order of the keys is part of the file."""
    out = {k: v for k, v in notes.items() if k not in (KIT_RECORD, 'generated_art')}
    out[KIT_RECORD] = kit_record(roster=roster)
    if 'generated_art' in notes:
        out['generated_art'] = notes['generated_art']
    return out


def _script_before(page: str, end: int, digest: str) -> int | None:
    """Where the script element that closes right before `end` starts, when its text has this digest; None otherwise."""
    close = end - len('</script>\n')
    if close < 0 or page[close:end] != '</script>\n':
        return None
    start = page.rfind('<script>', 0, close)
    while start >= 0:
        block = page[start + len('<script>'):close]
        if _digest(block) == digest:
            return start
        start = page.rfind('<script>', 0, start)
    return None


def stored_page_problem(page: str, code: str, record, *, roster: bool) -> str | None:
    """Why a STORED page, assembled with an earlier kit, may not be played by the daily replay; None when it may. The game's script block
    must hold game.js exactly, and the kit right before it must be the one the build recorded. As with core(), nothing else on the page is
    compared (the platform adds to it), and the record lives in the same repository as the page: this is not a proof against whoever can
    write both."""
    if not isinstance(record, dict) or not isinstance(record.get('studio'), str) or (roster and not isinstance(record.get('roster'), str)):
        return 'no recorded kit digest: built before the kit digest was recorded'
    game = page.find('<script>\n' + code + '\n</script>\n')
    if game < 0:
        return 'the game script of index.html is not game.js: the page was edited by hand'
    start = _script_before(page, game, record['studio'])
    if start is None:
        return 'the kit in index.html is not the kit the build recorded: the page was edited by hand'
    if roster and _script_before(page, start, record['roster']) is None:
        return 'the choosing screen in index.html is not the one the build recorded: the page was edited by hand'
    return None


def core(page: str) -> str | None:
    """The part of a page that must be exactly the assembler's: the kit's script block and the game's own, in that order. The platform's
    own transforms add to a page (a share preview's meta tags after the title, the brand part) and that is allowed; what the model may not
    change by hand, and the repair loop may not be asked to change, is the code that plays."""
    opening = '<script>' + STUDIO + '</script>\n<script>\n'
    start = page.find(opening)
    if start < 0:
        return None
    end = page.find('\n</script>', start + len(opening))
    return page[start:end + len('\n</script>')] if end > 0 else None
