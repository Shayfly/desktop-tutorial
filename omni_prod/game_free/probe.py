"""free_probe: a free-form game is played in a real Chromium before anyone calls it ready.

The model wrote the rules, so there is no contract to search and no promise of "winnable" to prove. What can be proven for ANY game
written against the Studio kit is proven here, on a computer's width with a keyboard and on a phone's width held both ways with a
touch screen:

  page_error         an uncaught exception or a console error (the game, or the kit refusing its definition)
  no_studio          the page has no Studio game: the code never called Studio.game
  blank_canvas       the canvas shows one flat colour once the game is running
  slow               fewer than 30 frames in a second
  play_area_small    the game fills less than 85% of the screen (it letterboxes itself into a strip), or its canvas covers less than 85% of the window
  play_not_declared  the game never set g.play = {x, y, w, h}: the pitch, the arena or the board is not declared, so its size on the screen cannot be checked
  (play_area_small also fires when the DECLARED playing area is under 45% of the screen on this screen, or sticks out of the canvas)
  player_not_tracked the game never called g.track(obj): nothing it declared as the player, the ball or the aim can be seen to move
  (an action button that shows no reaction at the start of a play is only a WARNING, in measures.control_warnings: a kick that needs the ball near is a working button)
  (controls_not_simultaneous is a WARNING too, in measures.control_warnings: with the stick held (or, with no stick, the direction button that moved the most), pressing an action button at the same time, with a second real finger, takes
                     the movement away: the game moved the declared fields at least twice the threshold alone and less than the threshold with the button held. A game whose verb is to stand still while the button is
                     held (aiming, charging) is warned and is fine. The warning is no finding: it refuses nothing and starts no repair round. A game that THROWS only when two fingers are down is still a page_error, like any crash;
                     measures.simultaneous_skipped says why the try was not made: no stick and no direction button, no action button, or a stick or a direction button that moves too little to lose anything)
  controls_dead      a REAL touch (pointer events from the browser, not the kit's own input) on the joystick, on a direction or action button, or a finger drag on the game, left every
                     tracked field exactly as a play with no touch leaves it (a stick or a direction button must move it by more than a few units)
  controls_overlap   an on-screen button sits on top of the joystick at rest: the thumb that should steer presses the button
  fake_controls      the game DRAWS a control on its canvas (a labelled circle, a joystick's two circles, an arrow) and a real touch on it moves nothing it declared
  missing_move_control  the brief asks for a joystick or direction buttons (a word check on the request, negations and look-alike words excluded) and the phone shows no movement control
  direction_dead     (phone play only) a direction the stick offers changes nothing the player sees: neither a tracked field nor the picture, alone and after the opposite direction
  hero_too_small, hero_too_big  (phone play only) the hero on a phone held sideways, against HERO_MIN_SHARE and HERO_MAX_SHARE of the screen's height (estimates: a warning, never a refusal; the builder returns them once, size_return.py)
  input_locked       (phone play) after an action button the stick is ignored: the player stands still over 0.6 s (0.9 s after a special) while the same push with no button walks him
  fighter_under_controls  (phone play, a game with fights) walking to a side puts the player under the stick or under the buttons
  hud_unreadable     the HUD's words are smaller than 14 physical pixels
  no_touch_controls  on a phone there is no way to play: no on-screen button, no stick and no pointer control; or a button under 44 px
  nondeterministic   the same seed and the same inputs do not give the same picture twice (a clock or Math.random got in)
  input_ignored      no input at all (keys, a drag, taps) changes the picture, against a play that does nothing
  no_end_screen      the game ended and its end screen is not shown
  counter_out_of_range  a screen or the canvas shows a step past its own total ("stage 3 / 2"), read as the player SEES it (right-to-left text flips a spaced slash)
  counter_unchecked  more than 60 different step counters were drawn on the canvas; the rest could not be checked
  save_rejected      g.save refused a key, a value or a save over 64 KB (the message says which)
  save_missing       the brief asks the game to keep the player's progress on the device and the game never calls g.save (a word check on the brief, negations excluded)
  save_never_loaded  the game saves and never loads (or, after a reload, no g.load ran): what it saved could never come back
  save_not_restored  a reload of the page and the game's saved values did not come back (the game's own g.load, or the kit's own round trip in this browser)
  photo_not_loaded   a picture the customer gave does not load
  photo_unused       the customer gave a picture and the game never draws it
  art_not_loaded     a picture generated for the game (hero, stage background) does not load
  art_unused         generated art exists and the game never draws it (the hero, a stage background, or not one of the generated sprites)

It measures, and does NOT judge: whether the game reaches an end under a simple bot, its score, how many distinct pictures the bot saw.
The declared playing area is measured against the screen between the kit's HUD band (g.safe.top) and its controls band (g.safe.bottom).
It warns, and does NOT refuse, when on a phone the declared playing area runs under the on-screen controls (measures.layout_warnings, play_under_controls).
Whether the game is the one the customer asked for and whether it looks good is for the visual reviewer (screenshots), not for a rule.

This file imports nothing of omni_prod: sandbox_script() stages its source into the browser sandbox and runs it there.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

# The probe is shipped to the browser sandbox as ONE file (see sandbox_script below), so it imports nothing from the package: this table is a copy of
# omni_prod/game_serve.IMAGE_TYPES, and tests/test_game_serve.py keeps the two equal.
IMAGE_TYPES = {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}

# The kinds of picture a player cannot do without: the hero, the enemies, the boss, the things to collect (collectible, powerup) and the obstacles (a gate, a goal). A prop, an npc, a projectile or a pose that has no picture is only a warning.
CRITICAL_ART_KINDS = ('hero', 'enemy', 'boss', 'collectible', 'powerup', 'obstacle')

DESKTOP = {'width': 1280, 'height': 800}
PHONE = {'width': 390, 'height': 844}
PHONE_SIDEWAYS = {'width': 844, 'height': 390}
MIN_FPS, MIN_TARGET_PX, MIN_HUD_PX, MIN_AREA = 30, 44, 14, 0.85
# The tallest figure the game draws with the art library, against the height of its playing area, on a phone held upright. ADVISORY (a measure, never a refusal). 0.08 is an ESTIMATE: it was
# chosen from the owner's complaint ("the characters are very small") and has NOT been measured on a real game. One name, so that it can be changed without a search.
PLAYER_MIN_SHARE = 0.08
# With phone play on (OMNI_GAME_PHONE_PLAY): the hero's height as a share of the screen's height on a phone held sideways. ESTIMATES from the owner's words ("neither too far nor too close"), not measured
# on a delivered game: 0.15 of 390 px is 58 px (his game's hero measured 31 px in the kit's own layout), 0.62 leaves no room for a jump under the HUD.
HERO_MIN_SHARE, HERO_MAX_SHARE = 0.15, 0.62
SIZE_KINDS = ('hero_too_small', 'hero_too_big')
SIZE_KINDS += ('input_locked', 'fighter_under_controls')   # the same rule for what only a play after a tap finds: a warning, returned once, never a failed delivery
STICK_WAYS = {'left': (-48, 0), 'right': (48, 0), 'up': (0, -48), 'down': (0, 48)}
ACROSS = 0.6      # of a full push: two directions pushed together stay inside the stick's circle, so the second does not shorten the first (a full diagonal would, and every direction would look alive)
HUD_OVERLAP_PX = 4         # two boxes must overlap by more than this in both directions to count (an edge that touches is not a collision)
HUD_OVERLAP_MAX_MESSAGES = 3


_HAS_ART = '() => { const a = window.__studio.stats().art; return a.hero.declared > 0 || a.stages.declared > 0 || (a.sprites || { declared: 0 }).declared > 0; }'          # the game has a picture of Google: its writer is never pointed at a person drawn in code


def _overlaps(a, b):
    return min(a['x1'], b['x1']) - max(a['x0'], b['x0']) > HUD_OVERLAP_PX and min(a['y1'], b['y1']) - max(a['y0'], b['y0']) > HUD_OVERLAP_PX


def hud_overlap_advice(st, chips, w) -> list:
    """hud_overlap (advisory): a string the GAME draws while it plays (measured by the kit from measureText) lies over the kit's HUD box or over the pause and sound buttons, or over another
    string of the game in the top quarter of the screen. The fix is g.hud.line(key, text): the kit writes the line inside its own HUD."""
    box = (st.get('hud') or {}).get('box')
    rects = st.get('textRects') or []
    if not rects:
        return []
    targets = ([('the HUD', {'x0': box['x'], 'y0': box['y'], 'x1': box['x'] + box['w'], 'y1': box['y'] + box['h']})] if box else []) + [('the pause or sound button', c) for c in chips]
    out, seen = [], set()
    for r in rects:
        for name, t in targets:
            if _overlaps(r, t) and r['t'] not in seen:
                seen.add(r['t'])
                out.append(f"hud_overlap (information): the game draws \"{r['t']}\" over {name} ({r['x0']:.0f},{r['y0']:.0f} to {r['x1']:.0f},{r['y1']:.0f} px); put the game's own HUD words in g.hud.line(key, text) and draw nothing of your own in the band above g.safe.top")
    top = [r for r in rects if r['y1'] <= w['voy'] + 0.25 * w['H'] * w['s']]
    for i, a in enumerate(top):
        for b in top[i + 1:]:
            if a['t'] != b['t'] and _overlaps(a, b) and (a['t'], b['t']) not in seen:
                seen.add((a['t'], b['t']))
                out.append(f"hud_overlap (information): the game draws \"{a['t']}\" and \"{b['t']}\" over each other near the top of the screen; one line each through g.hud.line(key, text)")
    return out[:HUD_OVERLAP_MAX_MESSAGES]


def player_too_small_advice(st, play, w) -> list:
    """player_too_small (advisory, ESTIMATE of the floor): on a phone held upright the tallest figure drawn with the art library is under PLAYER_MIN_SHARE of the playing area's height."""
    fig = st.get('figures') or {}
    if not play or not fig.get('count') or not (w.get('rot') or w['W'] < w['H']):      # rot: the phone is held upright and the play is turned
        return []
    play_px = play['h'] * w['s']
    if play_px > 0 and fig['maxPx'] < PLAYER_MIN_SHARE * play_px:
        return [f"player_too_small (information, the floor is an estimate): the tallest figure the game draws is {fig['maxPx']:.0f} px, {fig['maxPx'] / play_px:.1%} of the playing area's {play_px:.0f} px height; "
                f"at least {PLAYER_MIN_SHARE:.0%} reads on a phone (a character at scale 1 is about 100 units)"]
    return []
SQUARE_MIN_AREA = 0.25       # a board that spans a whole side of the screen (a square puzzle on a phone) may cover less than MIN_PLAY_AREA, never less than this
SPANS = 0.75                 # "spans a side": this share of the screen's width or height (a square board under the HUD)
BOARD_RATIO = (0.7, 1.4)     # and only a board (width over height near 1) may use that: a strip across the screen is not a board
LONG_HOLD, LONG_SETTLE = 240, 150      # the second, longer try of a control that seemed dead (a game with a countdown, a slow start)
MIN_PLAY_AREA = 0.45         # the DECLARED playing area (g.play), as a share of the screen it is played on
HOLD_STEPS = 45              # a real touch is held this many game steps (0.75 s) before the tracked state is read
SETTLE = 30                  # steps a play runs with no touch before the finger comes
DENSE = 12                   # steps read one by one after a touch starts and after it ends
SAMPLE_EVERY = 3             # the tracked fields are read every 3 game steps of a touch run
MIN_MOVE_UNITS = 4           # a stick or a direction button must move a tracked field by more than this many world units (0.015 of the short side, at least)
RUN_STEPS = 150
PROBE_FAILED = 'the probe itself failed: '      # a finding with this prefix is a bug of the probe or a browser that broke, never a fact about the game

MIN_SCREEN_SHARE = 0.30            # and, whatever the bands take, the declared playing area is at least this share of the whole screen (a square board keeps its own SQUARE_MIN_AREA)
UNDER_CONTROLS_SLACK = 0.02         # of g.H: a play area that ends this little under the controls' line is not warned about
# PAGE COORDINATES. On a phone held upright the kit shows a play turned a quarter (studio.js fit): the screen's pixels are no longer the page's own, where x runs along the game. Everything the
# probe compares with the canvas, the HUD or "left of / below" is read in the page's coordinates (PAGE_VIEW: IW, IH and box(element)); only a real touch is in screen pixels (_to_screen).
PAGE_VIEW = ("const rot = !!(window.__studio && window.__studio.world().rot), IW = rot ? innerHeight : innerWidth, IH = rot ? innerWidth : innerHeight, "
             "box = e => { const r = e.getBoundingClientRect(); if (!rot) return r; const l = r.top, t = innerWidth - r.right; "
             "return { left: l, top: t, x: l, y: t, width: r.height, height: r.width, right: l + r.height, bottom: t + r.width }; };")
_TURN = "() => window.__studio && window.__studio.world().rot ? innerWidth : null"


def _to_screen(page, points: list) -> list:
    """The screen pixels of points given in the page's coordinates (the same points when the page is not turned)."""
    vw = page.evaluate(_TURN)
    return list(points) if vw is None else [(vw - y, x) for x, y in points]


_NOT_BLANK = """() => { const c = document.getElementById('game'), x = c.getContext('2d'), seen = new Set();
  for (let i = 1; i < 16; i++) for (let j = 1; j < 9; j++) { const d = x.getImageData(Math.floor(c.width * i / 16), Math.floor(c.height * j / 9), 1, 1).data;
    seen.add((d[0] >> 2) + ',' + (d[1] >> 2) + ',' + (d[2] >> 2)); } return seen.size; }"""
_SCREEN = """() => { const s = document.getElementById('screen'), r = s.getBoundingClientRect();
  return { shown: !s.hidden && getComputedStyle(s).display !== 'none' && r.width > 0, title: document.getElementById('screen-title').textContent, text: s.innerText }; }"""
_VISUAL_COUNTERS = """() => { """ + PAGE_VIEW + """ const rows = [], root = document.getElementById('screen'); if (!root) return rows;
  const re = /(\\d{1,3})[\\s\\u200e\\u200f\\u2066-\\u2069]*\\/[\\s\\u200e\\u200f\\u2066-\\u2069]*(\\d{1,3})/g, walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) { const t = n.nodeValue; let m; re.lastIndex = 0;
    while ((m = re.exec(t))) { const a0 = m.index, a1 = a0 + m[1].length, b1 = m.index + m[0].length, b0 = b1 - m[2].length, r1 = document.createRange(), r2 = document.createRange();
      r1.setStart(n, a0); r1.setEnd(n, a1); r2.setStart(n, b0); r2.setEnd(n, b1);
      rows.push({ a: m[1], b: m[2], left_first: box(r1).left < box(r2).left, context: t.slice(Math.max(0, a0 - 24), a0) }); } }
  return rows; }"""
_CANVAS_BOX = """() => { const r = document.getElementById('game').getBoundingClientRect(), v = window.visualViewport;
  return { cw: r.width, ch: r.height, vw: v ? v.width : innerWidth, vh: v ? v.height : innerHeight }; }"""
_STICK_VISIBLE = """() => { const e = document.querySelector('.stick'); if (!e || e.hidden) return false; const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  return s.display !== 'none' && s.visibility !== 'hidden' && r.width >= 44 && r.height >= 44 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; }"""
_CHIP_RECTS = """() => { """ + PAGE_VIEW + """ return ['mute', 'pausebtn'].map(id => { const r = box(document.getElementById(id)); return { x0: r.left, y0: r.top, x1: r.right, y1: r.bottom }; }); }"""
_BUTTONS = """() => [...document.querySelectorAll('#touch .tb')].map(b => { const r = b.getBoundingClientRect();
  return { w: r.width, h: r.height, inside: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
           visible: getComputedStyle(b).display !== 'none' && r.width > 0 && !b.closest('[hidden]') }; })"""


_CONTROL_RECTS = """() => { """ + PAGE_VIEW + """ return [...document.querySelectorAll('#touch .tb')].map(b => { const r = box(b);
  return { name: b.getAttribute('aria-label') || '', button: b.getAttribute('data-button') || '', dir: b.classList.contains('dir'), x: r.left + r.width / 2, y: r.top + r.height / 2,
           visible: getComputedStyle(b).display !== 'none' && r.width > 0 && !b.closest('[hidden]') }; }); }"""
_TWO_FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))"
_STICK_RECT = """() => { """ + PAGE_VIEW + """ const e = document.querySelector('.stick'); if (!e) return null; const r = box(e); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width }; }"""

CUSTOMER = {      # what the customer reads, in plain Hebrew: the model gets the English message, the customer sees this
    'play_not_declared': 'המשחק לא סימן איפה משחקים, ולכן אי אפשר לוודא שהמגרש גדול מספיק על המסך.',
    'play_area_small': 'המגרש במשחק קטן מדי על המסך: רוב המסך ריק.',
    'player_not_tracked': 'המשחק לא סימן מי הדמות או הכדור שזזים, ולכן אי אפשר לוודא שהשליטה עובדת.',
    'controls_dead': 'המשחק לא מגיב לשליטה: לחצתי על הכפתורים או על הג\'ויסטיק והדמות לא זזה.',
    'controls_overlap': 'כפתור במשחק יושב על הג\'ויסטיק: כשמניחים את האגודל על הג\'ויסטיק לוחצים בטעות על הכפתור.',
    'input_locked': 'אחרי לחיצה על כפתור פעולה הדמות נתקעת: מזיזים את הג\'ויסטיק והיא לא זזה.',
    'fighter_under_controls': 'כשהטלפון לרוחב הדמות יכולה ללכת אל מתחת לג\'ויסטיק או לכפתורים ולהיעלם.',
    'direction_dead': 'יש כיוון בג\'ויסטיק שלא עושה כלום: הזזתי אליו ושום דבר לא קרה על המסך.',
    'hero_too_small': 'הדמות קטנה מדי על המסך כשהטלפון לרוחב.',
    'hero_too_big': 'הדמות גדולה מדי על המסך כשהטלפון לרוחב, וכמעט לא רואים מה מסביב.',
    'fake_controls': 'יש במשחק כפתורים או ג\'ויסטיק שרק מצוירים על המסך: לחצתי עליהם והמשחק לא הגיב.',
}


def _delta(a: list, b: list, fields_only: str | None = None) -> float:
    """The biggest difference between two reads of the tracked fields (declared().tracked). A field that is None on one side and a number on the other counts as infinite."""
    best = 0.0
    for ra, rb in zip(a, b):
        for k in ra:
            if fields_only and k not in fields_only:
                continue
            va, vb = ra.get(k), rb.get(k)
            if va is None or vb is None:
                if va != vb:
                    return float('inf')
                continue
            best = max(best, abs(va - vb))
    return best


def _touch(page, cdp, kind: str, points: list[tuple[float, float]]):
    """One real touch event of the browser (Input.dispatchTouchEvent): the page gets real pointer events with pointerType 'touch', the same as a finger (one id per finger)."""
    cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [{'x': x, 'y': y, 'id': i + 1} for i, (x, y) in enumerate(_to_screen(page, points))]})
    page.evaluate(_TWO_FRAMES)             # the page handles the event on its own schedule: the steps that follow must start after it did, or a run presses for fewer steps than another


def _touch_run(page, cdp, fingers: list[list[tuple[float, float]]] | None, steps: int = HOLD_STEPS, tail: int = 12, settle: int = SETTLE) -> dict:
    """A fresh play, then every finger down at the first point of its path, each walking the rest of its path (the game advances a share of `steps` after each move), all lifted, and `tail`
    more steps (a button that acts on release: a kick). Returns {step count: the tracked fields}, read every SAMPLE_EVERY steps all along (a jump is over by the end: only the way shows it),
    and under 'pictures' the picture at each of them. fingers None: a play with no finger at all, the same number of steps. The game is frozen (no real clock): the same seed and the same steps give
    the same state and the same picture, so any difference is the touch."""
    page.evaluate('() => window.__studio.start()')
    seen: dict = {}
    pictures: dict = {}

    def adv(n, every=SAMPLE_EVERY):
        for row in page.evaluate('([n, e]) => window.__studio.sample(n, e)', [n, every]):
            seen[row['s']] = row['v']
            pictures[row['s']] = row['h']
    adv(settle)                                          # a game starts with the hero still falling to the ground, the ball still placed: a real finger comes after that
    if fingers is None:
        # a shot that is on the screen for two steps is seen only by a read at every step: the steps after a touch starts and after it ends are read one by one, in both kinds of run
        # (a run with a finger of one or three points presses for exactly `steps` steps, see part below)
        adv(DENSE, 1)
        adv(steps - DENSE)
        adv(DENSE, 1)
        adv(tail - DENSE)
    else:
        longest = max(len(f) for f in fingers)
        part = max(SAMPLE_EVERY, steps // longest // SAMPLE_EVERY * SAMPLE_EVERY)
        _touch(page, cdp, 'touchStart', [f[0] for f in fingers])
        adv(DENSE, 1)
        adv(part - DENSE)
        for i in range(1, longest):
            _touch(page, cdp, 'touchMove', [f[min(i, len(f) - 1)] for f in fingers])
            adv(part)
        _touch(page, cdp, 'touchEnd', [])
        adv(DENSE, 1)
        adv(tail - DENSE + steps - part * longest)         # the same number of steps as the run with no finger: a picture that moves with the clock must not differ by it
    seen['pictures'] = pictures                          # the picture at every sampled step: a shot that has left the screen by the end was still seen on the way
    return seen


def _delta_runs(a: dict, b: dict) -> float:
    """The biggest difference between two touch runs at the step counts both read."""
    return max((_delta(a[s], b[s]) for s in a.keys() & b.keys() if s != 'pictures'), default=0.0)


def _picture_differs(a: dict, b: dict) -> bool:
    return any(a['pictures'][s] != b['pictures'][s] for s in a['pictures'].keys() & b['pictures'].keys())


def _same_place(a: list, b: list) -> list:
    """The drawn controls of `a` that stand in the same place in `b` (2 px): a wheel, a coin or a bouncing ball in a corner moves, a button does not."""
    return [x for x in a if any(abs(x['x'] - y['x']) <= 2 and abs(x['y'] - y['y']) <= 2 and abs(x['r'] - y['r']) <= 2 for y in b)]


def _way_answers(page, cdp, at, there, back) -> bool:
    """A stick direction that did nothing alone, tried where it has a meaning: after the opposite one (the hero stood at that edge), after and together with each direction across it (a snake that already
    heads there, a car that steers only while it drives). Every try is compared with the same path without the direction, first short and then long (a countdown at the start)."""
    across = [(at[0] + dy, at[1] + dx) for dx, dy in ((there[0] - at[0], there[1] - at[1]), (back[0] - at[0], back[1] - at[1]))]
    for kw in ({}, {'steps': LONG_HOLD, 'settle': LONG_SETTLE, 'tail': 24}):
        for first in (back, *across):
            tries = [([at, first, there], [at, first, at])]
            if first is not back:
                half = (at[0] + ACROSS * (first[0] - at[0]), at[1] + ACROSS * (first[1] - at[1]))
                both = (half[0] + ACROSS * (there[0] - at[0]), half[1] + ACROSS * (there[1] - at[1]))
                tries.append(([at, half, both], [at, half, half]))
            for path, without in tries:
                one, two = _touch_run(page, cdp, [path], **kw), _touch_run(page, cdp, [without], **kw)
                if _delta_runs(one, two) != 0 or _picture_differs(one, two):
                    return True
    return False


def _hero_px(page) -> float:
    """The tallest the hero was drawn, in screen pixels; a fighter of a roster is measured in his fight, not on the choosing screen. 0: nothing drawn with the kit's pictures or its art library, so
    nothing is judged."""
    if page.evaluate('() => window.__studio.toTheFight(true)'):
        page.evaluate('() => { window.__studio.start(); window.__studio.advance(30); }')
    page.evaluate('() => window.__studio.toTheFight(false)')
    return round(page.evaluate('() => { const s = window.__studio.stats(); return s.phone.heroPx || s.figures.maxPx; }'), 1)


LOCK_STEPS = 90              # the stick is held this long after a tap (1.5 s)
LOCK_S, LOCK_SPECIAL_S = 0.6, 0.9      # how long the player may stand still while the same push with no tap walks him
UNDER_STEPS = 300            # a walk to one side, long enough to cross a phone's screen


def _hold_run(page, cdp, tap, stick, way: int, steps: int) -> list:
    """A fresh play; the button `tap` (or nothing, for the same number of steps); then the stick held to one side for `steps`. [(camera x, the player's x)] every 3 steps."""
    page.evaluate('() => window.__studio.start()')
    sample = lambda n: page.evaluate('n => window.__studio.sample(n, 3).map(r => ({ x: r.v.length ? r.v[0].x : null }))', n)
    sample(SETTLE)
    if tap:
        _touch(page, cdp, 'touchStart', [tap])
    sample(3)
    if tap:
        _touch(page, cdp, 'touchEnd', [])
    at = (stick['x'], stick['y'])
    _touch(page, cdp, 'touchStart', [at])
    _touch(page, cdp, 'touchMove', [(at[0] + way * 48, at[1])])
    rows = [r['x'] for r in sample(steps)]
    _touch(page, cdp, 'touchEnd', [])
    return rows


def _stood_still(with_tap: list, without: list) -> float:
    """The longest time (s) the player did not move after the tap while, at the same moments, he walked without it."""
    longest = now = 0
    for i in range(1, min(len(with_tap), len(without))):
        a, b, c, d = with_tap[i - 1], with_tap[i], without[i - 1], without[i]
        now = now + 1 if None not in (a, b, c, d) and abs(b - a) < 0.2 and abs(d - c) > 1.0 else 0
        longest = max(longest, now)
    return longest * 3 / 60


def _locked_and_hidden(page, cdp, stick: dict, buttons: list, thr: float, bad, m: dict) -> None:
    """Tap an action button, then push the stick: is he held? And with fights in the game, can he walk under the controls? A game in which the player does not walk is not judged."""
    walks, rows = {}, []
    for way in (1, -1):
        free = _hold_run(page, cdp, None, stick, way, LOCK_STEPS)
        if None not in free and free and abs(free[-1] - free[0]) >= 2 * thr:
            walks[way] = free
    if not walks:
        return
    way, free = next(iter(walks.items()))
    fights = False
    for b in buttons[:4]:
        held = _hold_run(page, cdp, (b['x'], b['y']), stick, way, LOCK_STEPS)
        word = page.evaluate('() => window.__studio.stats().struck')
        fights = fights or word is not None
        still = _stood_still(held, free)
        rows.append({'button': b['button'] or b['name'], 'still_s': round(still, 2), 'struck': word})
        if word != 'heavy' and still > (LOCK_SPECIAL_S if word == 'special' else LOCK_S):
            bad('input_locked', f"after a tap on button {b['name']} the stick is ignored for {still:.1f} s (the same push with no tap walks the player): the player's action must not hold him longer than 0.5 s (0.8 s for a special). "
                                "Move him with actor.go on every step, call actor.act on every press, and never block input for a motion's length", CUSTOMER['input_locked'])
            break
    m['after_a_tap'] = rows
    if not fights and not page.evaluate('() => window.__studio.stats().fight'):
        return
    for side in walks:
        _hold_run(page, cdp, None, stick, side, UNDER_STEPS)
        x = page.evaluate('() => { const s = window.__studio.stats(), v = window.__studio.declared().tracked[0].x, z = s.phone.zoom || 1; return { at: (v - s.phone.camX) * z, left: s.phone.safe.left, right: s.W - s.phone.safe.right, W: s.W }; }')
        if not page.evaluate('() => window.__studio.stats().fight'):
            continue          # no opponent is in the fight any more: nothing keeps him in, and nothing is said
        if x['left'] > 0 and 0 <= x['at'] <= x['W'] and not x['left'] - 1 <= x['at'] <= x['right'] + 1:          # on the screen and under them: who left the screen is not under a control
            bad('fighter_under_controls', f"walking {'right' if side > 0 else 'left'} the player ends at x {x['at']:.0f} on the screen, under the controls (they cover x below {x['left']:.0f} and above {x['right']:.0f}): keep every fighter between "
                                          "g.cam.x + g.safe.left and g.cam.x + g.W - g.safe.right (left and right of Studio.actor, or move the camera with him)", CUSTOMER['fighter_under_controls'])
            return


def _real_controls(page, ctx, vp: dict, ctl: dict, W: float, H: float, bad, m: dict, *, ways: bool = True):      # bad(kind, message, customer): _run's bad_for_customer; vp: the PAGE's size (turned: wide)
    """Controls that work with a real finger (phone only). Nothing of the kit's own input is bypassed: pointer events reach the .stick, the .tb buttons and the canvas as a finger sends them.
    A control is judged dead only on evidence that it is: nothing it could change moved (the tracked fields, and for a button also the picture), after a short try and a long one."""
    thr = max(MIN_MOVE_UNITS, 0.015 * min(W, H))
    cdp = ctx.new_cdp_session(page)
    if not page.evaluate('() => window.__studio.declared().tracked.length'):
        bad('player_not_tracked', 'the game never called g.track(obj): declare what the player moves (the player, the ball, the aim) with g.track(obj) in init, for example: g.state.player = { x: 100, y: 200 }; g.track(g.state.player);', CUSTOMER['player_not_tracked'])
        return
    drawn_before = page.evaluate('() => window.__studio.drawnControls()')
    idle_runs: dict = {}
    rows, dead, warnings = [], [], []
    cw, ch = vp['width'], vp['height']

    def idle(long: bool):
        if long not in idle_runs:
            idle_runs[long] = _touch_run(page, cdp, None, **({'steps': LONG_HOLD, 'settle': LONG_SETTLE, 'tail': 24} if long else {}))
        return idle_runs[long]

    def wiggle(x, y):                                  # a thumb that pushes a stick right, then up
        return [(x, y), (x + 48, y), (x + 48, y - 48)]

    def measure(tries, long: bool, combo, picture: bool):
        """The most any of the finger sets moves a tracked field (or, for a button, changes the picture: inf) against a play with no finger; with `combo` the set is held together with a move."""
        kw = {'steps': LONG_HOLD, 'settle': LONG_SETTLE, 'tail': 24} if long else {}
        base = idle(long) if combo is None else _touch_run(page, cdp, [combo], **kw)
        best = 0.0
        for t in tries:
            run = _touch_run(page, cdp, t if combo is None else [combo, *t], **kw)
            best = max(best, _delta_runs(run, base))
            if picture and _picture_differs(run, base):
                best = float('inf')
        return best

    def judge(label: str, tries, need_move: bool, combo=None, picture: bool = False):
        """Returns the most the control moved; dead means nothing at all (or, for a movement control, less than `thr`), in a short try and in a long one."""
        best = 0.0
        for long in (False, True):
            best = measure(tries, long, None, picture)
            if best == 0 and combo is not None:
                best = measure(tries, long, combo, picture)
            if best != 0 and not (need_move and best < thr):
                break
        rows.append({'control': label, 'moved': round(best, 3) if best != float('inf') else 'inf', 'needs': thr if need_move else '>0'})
        return best
    buttons = [b for b in page.evaluate(_CONTROL_RECTS) if b['visible']]
    mover = None                                       # a finger that moves the player, for the buttons that only modify a move
    st = page.evaluate(_STICK_RECT) if ctl['move'] == 'stick' else None
    if st:
        under = page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e && e.closest('#touch .tb') ? (e.closest('.tb').getAttribute('aria-label') || 'a button') : null; }", list(_to_screen(page, [(st['x'], st['y'])])[0]))
        if under:
            bad('controls_overlap', f"the on-screen button {under!r} is on top of the joystick: a thumb put on the joystick presses the button instead", CUSTOMER['controls_overlap'])
        if judge('stick', [[wiggle(st['x'], st['y'])]], True) < thr:
            dead.append(('stick', 'controls_dead'))
        mover = wiggle(st['x'], st['y'])
        phone = page.evaluate('() => window.__studio.stats().phone')
        if ways and phone and vp['width'] > vp['height']:       # phone play, judged once (the sideways pass; the upright pass shows the same play turned): every direction the stick offers is seen to do something (the owner pressed "down" and nothing happened)
            if page.evaluate('() => window.__studio.toTheFight(true)'):          # a roster of fighters: in the fight, not on the choosing screen
                idle_runs.clear()
            for way in phone['ways']:
                (dx, dy), at = STICK_WAYS[way], (st['x'], st['y'])
                there, back = (at[0] + dx, at[1] + dy), (at[0] - dx, at[1] - dy)
                best = judge(f'stick {way}', [[[at, there]]], False, picture=True)
                if best == 0:                          # the hero may stand at that edge already: from the opposite side it can move
                    if not _way_answers(page, cdp, at, there, back):
                        dead.append((f'stick {way}', 'direction_dead'))
            if page.evaluate('() => window.__studio.toTheFight(true)'):
                idle_runs.clear()
            _locked_and_hidden(page, cdp, st, [b for b in buttons if not b['dir']], thr, bad, m)
            if page.evaluate('() => window.__studio.toTheFight(false)'):
                idle_runs.clear()
    dirs = [b for b in buttons if b['dir']]
    if dirs:        # direction buttons are one group: a platformer's "down" may do nothing, but not every direction
        moved = [judge(f"button {b['name']}", [[[(b['x'], b['y'])]]], True) for b in dirs]
        if max(moved) < thr:
            dead.append(('direction buttons ' + ', '.join(b['name'] for b in dirs), 'controls_dead'))
        best = max(dirs, key=lambda b: moved[dirs.index(b)])
        if mover is None:
            mover = [(best['x'], best['y'])]
    for b in buttons:
        if not b['dir']:        # an action may shoot, kick or spawn something nobody tracks: a change of the picture is an answer too
            if judge(f"button {b['name']}", [[[(b['x'], b['y'])]]], False, combo=mover, picture=True) == 0:
                # a kick that works only near the ball, a power-up that needs a pickup: no visible reaction at the start is a warning in the evidence, never a refusal (the coordinator's rule, 2026-12-20)
                warnings.append(f"button {b['name']}: nothing tracked moved and the picture did not change at the start of a play; if it acts on something nobody tracks, add that field to g.track(obj, ['x', 'y', 'field'])")
    held, skipped = [], None     # the evidence of the two-finger try, apart from the rows of the single controls (m['real_touch']), and why it was not made
    steer = None                 # (what steers, the finger that steers): the stick, or else the direction button that moved the most, held still
    if st:
        steer = ('the stick', mover)
    elif dirs:
        steer = (f"direction button {best['name']}", mover)
    if steer is None:
        skipped = 'no stick and no direction button: games played by pointer are not tried with an action button yet'
    else:                        # the thumb that steers and the one that presses are two fingers at once: a press that stops the steering is a warning, never a refusal
        actions = [b for b in buttons if not b['dir']][:4]
        if not actions:
            skipped = f'no action button to hold together with {steer[0]}'
        else:
            alone = _delta_runs(_touch_run(page, cdp, [steer[1]]), idle(False))
            if alone < 2 * thr:  # the movement alone must be clear, so a loss of it with a button held is the button's doing
                skipped = f'{steer[0]} alone moved the declared fields {alone:.1f} units, under twice the threshold ({2 * thr:.1f}): nothing to lose'
            else:
                for b in actions:
                    both = _delta_runs(_touch_run(page, cdp, [steer[1], [(b['x'], b['y'])]]), idle(False))
                    held.append({'control': f"{steer[0]} with button {b['name']} held", 'moved': round(both, 3), 'alone': round(alone, 3), 'needs': thr})
                    if both < thr:
                        warnings.append(f"controls_not_simultaneous: holding button {b['name']} together with {steer[0]} stopped the movement (it moved {alone:.0f} units alone and {both:.0f} with the button held); "
                                        "if the game's verb is to stand still while the button is held (aiming, charging) this is fine, otherwise let the movement go on while the button is pressed")
    if ctl['pointer']:
        paths = [[(cw * .5, ch * .75), (cw * .35, ch * .55), (cw * .25, ch * .35)], [(cw * .3, ch * .6), (cw * .7, ch * .5), (cw * .8, ch * .3)],
                 [(cw * .5, ch * .45), (cw * .5, ch * .6), (cw * .5, ch * .78)], [(cw * .5, ch * .5)], [(cw * .3, ch * .4)]]
        if judge('finger on the game', [[p] for p in paths], False, picture=True) == 0:
            dead.append(('finger on the game', 'controls_dead'))
    drawn = _same_place(drawn_before, page.evaluate('() => window.__studio.drawnControls()'))
    for d in drawn[:4]:
        if d['kind'] == 'button' and (ctl['pointer'] or re.search(r'\d', d['label']) or len(d['label']) > 2):
            continue                                   # a labelled circle in a game played by pointer, or a number in a badge: it may be the game's own picture
        if d['kind'] == 'stick' and not (d['x'] < cw * .5 and d['y'] > ch * .6 and 30 <= d['r'] <= 90):
            continue                                   # two circles that are not where a thumb rests are a wheel, a target or a coin
        where = f"at ({d['x']:.0f}, {d['y']:.0f}) px, radius {d['r']:.0f}"
        label = f"drawn {d['kind']} {d['label']} {where}".replace('  ', ' ')
        if judge(label, [[wiggle(d['x'], d['y']) if d['kind'] == 'stick' else [(d['x'], d['y'])]]], False, picture=True) == 0:
            dead.append((label, 'fake_controls'))
    m['real_touch'] = rows
    # OMNI_GAME_BUTTONS (window.__ownMotions, game_free/buttons.py): a real finger on every action button once more, and what the player's character was asked to play in that press. Judged there, not here.
    if ways and page.evaluate('() => !!(window.__studio.motionsAsked && window.__studio.motionsAsked() !== null)'):
        if page.evaluate('() => window.__studio.toTheFight(true)'):          # a roster of fighters: in the fight, not on the choosing screen
            idle_runs.clear()

        def asked_in(fingers) -> list:
            _touch_run(page, cdp, fingers)
            return page.evaluate('() => window.__studio.motionsAsked()')
        m['button_actions'] = {'idle': asked_in(None), 'buttons': [{'button': b['button'], 'asked': asked_in([[(b['x'], b['y'])]])} for b in buttons if not b['dir']]}
        if page.evaluate('() => window.__studio.toTheFight(false)'):
            idle_runs.clear()
    if held:
        m['simultaneous'] = held
    elif skipped:
        m['simultaneous_skipped'] = skipped
    if warnings:
        m['control_warnings'] = warnings
    idle_ways = [n.split()[-1] for n, k in dead if k == 'direction_dead']
    if idle_ways:
        bad('direction_dead', f"pushing the stick {', '.join(idle_ways)} changes nothing: no tracked field and no picture, alone and after the opposite direction. Leave it out of controls.ways (controls: {{ move: 'stick', ways: ['left', 'right', 'up'] }}) and the stick does not show it, "
                              "or make it do something the player sees at once (up jumps). Never squash a picture to make a character duck", CUSTOMER['direction_dead'])
    for kind in ('controls_dead', 'fake_controls'):
        names = [n for n, k in dead if k == kind]
        if names:
            bad(kind, ('a real touch on ' + ', '.join(names) + ' left every tracked field exactly as a play with no touch leaves it, in a short try and a long one' + (' (a stick or a direction button must move it by more than ' + str(thr) + ' units)' if kind == 'controls_dead' else '')
                       + (': if it moves something the game does not track, add that field to g.track(obj, [\'x\', \'y\', \'field\'])' if kind == 'controls_dead' else ': it is drawn on the canvas and nothing reacts; declare controls.move / controls.buttons (the kit draws and wires them) or read input.pointer')), CUSTOMER[kind])


def _chromium():
    from playwright.sync_api import sync_playwright
    return sync_playwright


def _spans_square_board(pl: dict, w: dict, cw: float, ch: float) -> bool:
    """A board about as wide as it is tall that spans SPANS of the screen's width or height (a square puzzle on a phone): the absolute floor lets it keep SQUARE_MIN_AREA."""
    ratio = pl['w'] / pl['h']
    return BOARD_RATIO[0] <= ratio <= BOARD_RATIO[1] and max(pl['w'] * w['s'] / cw, pl['h'] * w['s'] / ch) >= SPANS


def _launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


def _scripts(W: float, H: float, kind: str) -> list[tuple[str, list]]:
    """The inputs tried against a quiet play: held keys, a tap, drags. Coordinates are world units."""
    return [
        ('left', [[5, 'left', True], [100, 'left', False]]),
        ('right', [[5, 'right', True], [100, 'right', False]]),
        ('up', [[5, 'up', True], [90, 'up', False]]),
        ('down', [[5, 'down', True], [90, 'down', False]]),
        ('action', [[5, 'action', True], [30, 'action', False], [60, 'action', True], [80, 'action', False]]),
        ('action2', [[5, 'action2', True], [40, 'action2', False]]),
        ('action3', [[5, 'action3', True], [40, 'action3', False]]),
        ('action4', [[5, 'action4', True], [40, 'action4', False]]),
        ('drag', [[3, 'pointer', W * .5, H * .75, True], [20, 'pointer', W * .35, H * .55, True], [45, 'pointer', W * .25, H * .35, True], [60, 'pointer', W * .25, H * .35, False]]),
        ('drag2', [[3, 'pointer', W * .3, H * .6, True], [25, 'pointer', W * .7, H * .5, True], [50, 'pointer', W * .8, H * .3, True], [70, 'pointer', W * .8, H * .3, False]]),
        ('tap', [[10, 'pointer', W * .5, H * .5, True], [14, 'pointer', W * .5, H * .5, False], [50, 'pointer', W * .3, H * .4, True], [54, 'pointer', W * .3, H * .4, False]]),
    ]


def _bot(W: float, H: float, seconds: int = 90) -> list:
    """A deliberately simple player, the same every time: keys and drags in a repeating pattern. It does not know the game."""
    out, t, i = [], 5, 0
    names = ['left', 'right', 'up', 'down']
    while t < seconds * 60:
        k = names[i % 4]
        out += [[t, k, True], [t + 25, k, False]]
        if i % 3 == 0:
            out += [[t + 8, 'action', True], [t + 14, 'action', False]]
        if i % 5 == 0:
            out += [[t + 4, 'pointer', W * (.2 + .15 * (i % 5)), H * (.3 + .1 * (i % 4)), True], [t + 20, 'pointer', W * (.8 - .1 * (i % 4)), H * .5, True], [t + 26, 'pointer', W * .5, H * .5, False]]
        t += 32
        i += 1
    return sorted(out, key=lambda e: e[0])


def _run(browser, url: str, *, phone: bool, sideways: bool, where: str, bot: bool = True) -> tuple[list[dict], dict]:
    findings, m = [], {}

    def bad(kind, msg):
        findings.append({'kind': kind, 'where': where, 'message': msg})

    def bad_for_customer(kind, msg, customer):
        """A finding the customer would notice: the sentence in plain Hebrew (CUSTOMER) is its own field and also ends the message, which is all the build's failure text carries."""
        findings.append({'kind': kind, 'where': where, 'message': f'{msg} | {customer}', 'customer': customer})
    vp = (PHONE_SIDEWAYS if sideways else PHONE) if phone else DESKTOP
    ctx = browser.new_context(viewport=vp, has_touch=phone, is_mobile=phone, device_scale_factor=1)
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)[:300]))
    page.on('console', lambda msg: errors.append(msg.text[:300]) if msg.type == 'error' else None)
    try:
        page.goto(url, wait_until='load')
        page.wait_for_timeout(350)
        if not page.evaluate('() => !!(window.Studio && window.__studio)'):
            bad('no_studio', 'the page has no running Studio game' + (f': {errors[0]}' if errors else ''))
            return findings + [{'kind': 'page_error', 'where': where, 'message': e} for e in errors[:3]], m
        scr = page.evaluate(_SCREEN)
        if not scr['shown'] or not scr['text'].strip():
            bad('page_error', 'the start screen is not shown with its words')
        page.evaluate('() => window.__studio.start()')
        page.wait_for_timeout(1100)
        st = page.evaluate('() => window.__studio.stats()')
        w = page.evaluate('() => window.__studio.world()')
        m['stats'] = {k: st[k] for k in ('status', 'frames', 'W', 'H', 'hudPx', 'touch')}
        if st['status'] != 'playing':
            bad('page_error', f"the game is {st['status']!r} one second after it started, with no input")
        if page.evaluate(_NOT_BLANK) < 4:
            bad('blank_canvas', 'the canvas shows (almost) one colour while the game runs')
        f0 = page.evaluate('() => window.__studio.stats().frames')
        page.wait_for_timeout(1000)
        fps = page.evaluate('() => window.__studio.stats().frames') - f0
        m['fps'] = fps
        if fps < MIN_FPS:
            bad('slow', f'{fps} frames in one second; at least {MIN_FPS}')
        cw, ch = (vp['height'], vp['width']) if w.get('rot') else (vp['width'], vp['height'])      # the screen as the game sees it (a turned play is wide)
        frac = (w['W'] * w['s']) * (w['H'] * w['s']) / (cw * ch)
        m['area'] = round(frac, 3)
        if frac < MIN_AREA:
            bad('play_area_small', f'the game fills {frac:.0%} of the screen; at least {MIN_AREA:.0%}')
        box = page.evaluate(_CANVAS_BOX)
        cover = (box['cw'] * box['ch']) / max(1.0, box['vw'] * box['vh'])
        m['canvas_cover'] = round(cover, 3)
        if cover < MIN_AREA:
            bad('play_area_small', f"the game's canvas covers {cover:.0%} of the window ({box['cw']:.0f} x {box['ch']:.0f} of {box['vw']:.0f} x {box['vh']:.0f}); at least {MIN_AREA:.0%}")
        decl = page.evaluate('() => window.__studio.declared()')
        if decl['play'] is None:
            bad_for_customer('play_not_declared', 'the game never set g.play = {x, y, w, h} (world units) to the area where the game is played (the pitch, the arena, the board)' + (f": g.play is a {decl['playRaw']}, not an object of four finite numbers" if decl['playRaw'] else '') + '; add it to update, for example: g.play = { x: 0, y: 0, w: g.W, h: g.H - g.safe.bottom };', CUSTOMER['play_not_declared'])
        else:
            pl = decl['play']
            # the share of the USABLE screen: the band of the HUD (g.safe.top) and the band of the on-screen controls (g.safe.bottom) are the kit's, so a game that keeps its playing
            # area between them, as the prompt asks, is measured against what is left (a phone held sideways: a 102-unit HUD band of 390 px took a stick-and-turbo layout to 44.5%)
            # the bands are the kit's own copy (stats().bands), never g.safe: a game can write g.safe (g.safe.bottom = g.H would make any strip "fill" what is left)
            sf = st.get('bands') or {}
            usable = max(0.01, (w['H'] - (sf.get('top') or 0) - (sf.get('bottom') or 0)) / w['H'])      # 0.01: only a guard against dividing by zero (the 30% floor below decides)
            whole = (pl['w'] * pl['h'] * w['s'] * w['s']) / (cw * ch)
            share = whole / usable
            m['play'] = {'rect': pl, 'share': round(share, 3), 'usable': round(usable, 3), 'whole': round(whole, 3)}
            if pl['w'] <= 0 or pl['h'] <= 0 or pl['x'] < -1 or pl['y'] < -1 or pl['x'] + pl['w'] > w['W'] + 1 or pl['y'] + pl['h'] > w['H'] + 1:
                bad_for_customer('play_area_small', f"g.play {pl} is empty or sticks out of the canvas ({w['W']:.0f} x {w['H']:.0f} units)", CUSTOMER['play_area_small'])
            elif share < MIN_PLAY_AREA and not (share >= SQUARE_MIN_AREA and BOARD_RATIO[0] <= pl['w'] / pl['h'] <= BOARD_RATIO[1] and max(pl['w'] * w['s'] / cw, pl['h'] * w['s'] / ch) >= SPANS):
                bad_for_customer('play_area_small', f"the declared playing area (g.play) is {share:.0%} of the screen between the HUD and the controls; at least {MIN_PLAY_AREA:.0%} (or {SQUARE_MIN_AREA:.0%} of the whole screen for a square board that spans the screen's width or height): lay it out from g.W and g.H so it fills the screen", CUSTOMER['play_area_small'])
            elif whole < MIN_SCREEN_SHARE and share >= MIN_PLAY_AREA and not (whole >= SQUARE_MIN_AREA and _spans_square_board(pl, w, cw, ch)):      # the floor; a square board keeps its SQUARE_MIN_AREA
                bad_for_customer('play_area_small', f"the declared playing area (g.play) is {whole:.0%} of the whole screen; at least {MIN_SCREEN_SHARE:.0%} of it, whatever the HUD and the controls take: lay it out from g.W and g.H so it fills the screen", CUSTOMER['play_area_small'])
        if st['hudPx'] < MIN_HUD_PX - 0.01:
            bad('hud_unreadable', f"the HUD's words are {st['hudPx']:.1f} px; at least {MIN_HUD_PX}")
        if phone:
            ctl = st['controls']
            btns = [b for b in page.evaluate(_BUTTONS) if b['visible']]
            m['buttons'] = len(btns)
            m['controls'] = {'move': ctl['move'], 'buttons': len(btns), 'pointer': ctl['pointer'], 'stick_visible': page.evaluate(_STICK_VISIBLE)}
            if not btns and not ctl['pointer'] and ctl['move'] != 'stick':
                bad('no_touch_controls', 'on a phone there is no on-screen button, no stick and no pointer control: the game cannot be played')
            for b in btns:
                if min(b['w'], b['h']) < MIN_TARGET_PX or not b['inside']:
                    bad('no_touch_controls', f"a control is {min(b['w'], b['h']):.0f} px or outside the screen; at least {MIN_TARGET_PX} px and inside")
                    break
            # the on-screen controls cover the bottom band (g.safe.bottom): a playing area that runs under them puts what the player must see under a thumb (the owner's game, 2026-12-20:
            # asteroids under the joystick). A WARNING in measures.layout_warnings, never a refusal: a platformer's ground may lie under the buttons on purpose.
            sb, pl = (st.get('bands') or {}).get('bottom') or 0, decl.get('play')
            if sb > 0 and pl and pl['y'] + pl['h'] > w['H'] - sb + UNDER_CONTROLS_SLACK * w['H']:
                m['layout_warnings'] = [f"play_under_controls: g.play reaches {pl['y'] + pl['h']:.0f} of {w['H']:.0f} units, and the on-screen controls cover everything below {w['H'] - sb:.0f} (g.H - g.safe.bottom): "
                                        "keep the playing area, and what moves in it, above g.H - g.safe.bottom"]
            # ADVISORY ONLY (2026-12-21, the owner's "it still looks like code"): two findings that are information in the measures, never a refusal. A gate no model can repair fails a build
            # for nothing, and these two have not been measured on a real game yet.
            advice = hud_overlap_advice(st, page.evaluate(_CHIP_RECTS), w) + player_too_small_advice(st, decl.get('play'), w)
            if advice:
                m['layout_warnings'] = (m.get('layout_warnings') or []) + advice
        # determinism and input effect: the same seed, scripted input, the picture compared
        W, H = w['W'], w['H']

        page.evaluate('() => window.__studio.freeze(true)')
        page.evaluate('() => window.__studio.persist(false)')      # the replays start from the saved state of this moment and write nothing to the device

        def play(script, steps=RUN_STEPS):
            page.evaluate('() => window.__studio.start()')
            status = page.evaluate('([n, s]) => window.__studio.run(n, s)', [steps, script])
            return page.evaluate('() => window.__studio.hash()'), status
        idle1, _ = play([])
        idle2, _ = play([])
        if idle1 != idle2:
            bad('nondeterministic', 'the same seed and no input gave two different pictures: a clock or Math.random is in the game')
        changed = []
        usable = None
        if phone:        # a phone has no keyboard: only the inputs the game declared for a finger count as an answer
            ctl = st['controls']
            usable = set()
            if ctl['pointer']:
                usable |= {'drag', 'drag2', 'tap'}
            if ctl['move'] in ('lr', 'dpad', 'stick'):
                usable |= {'left', 'right'} | ({'up', 'down'} if ctl['move'] in ('dpad', 'stick') and (st.get('phone') or {}).get('axis') != 'x' else set())
            usable |= {n for n in ctl.get('buttonNames', []) if n in ('action', 'action2', 'action3', 'action4')}
        for name, script in _scripts(W, H, ''):
            if usable is not None and name not in usable or name in ('action3', 'action4') and name not in st['controls'].get('buttonNames', []):
                continue          # the third and fourth buttons are tried only in a game that has them: every other game is played as before
            h, _ = play(script)
            h2, _ = play(script)
            if h != h2:
                bad('nondeterministic', f'the same seed and the same input ({name}) gave two different pictures')
                break
            if h != idle1:
                changed.append(name)
        m['inputs_that_change_the_picture'] = changed
        if changed:     # the replays above draw once, at the end of a play: a role that walks is seen walking only by a play that draws while it moves (here every 3rd step, after the comparisons)
            by_name = dict(_scripts(W, H, ''))
            # right and left both, when both moved the picture: a hero at the left wall is only seen walking by the right key and one at the right wall by the left; else the first that did
            for nm in [n for n in ('right', 'left') if n in changed] or [next(n for n in by_name if n in changed)]:
                page.evaluate('() => window.__studio.start()')
                page.evaluate('([n, s]) => window.__studio.run(n, s, 3)', [RUN_STEPS, by_name[nm]])
        if not changed:
            bad('input_ignored', 'no ' + ('control a finger has (drag, tap, buttons, stick)' if phone else 'key, drag or tap') + ' changed the picture compared with a play that does nothing')
        if phone:
            _real_controls(page, ctx, {'width': cw, 'height': ch}, st['controls'], W, H, bad_for_customer, m, ways=sideways)
            if sideways and (st.get('phone') or {}).get('moves'):
                m['hero_px'] = _hero_px(page)
                share = m['hero_px'] / vp['height']
                if 0 < share < HERO_MIN_SHARE:
                    bad_for_customer('hero_too_small', f"on a phone held sideways the hero is {m['hero_px']:.0f} px, {share:.0%} of the screen's height; at least {HERO_MIN_SHARE:.0%}: size it with g.ofPlay(0.3) "
                                                       '(g.ofPlay(0.42) for fighters) and let the stage scroll with g.camFollow(player.x, null) instead of showing it whole', CUSTOMER['hero_too_small'])
                elif share > HERO_MAX_SHARE:
                    bad_for_customer('hero_too_big', f"on a phone held sideways the hero is {m['hero_px']:.0f} px, {share:.0%} of the screen's height; at most {HERO_MAX_SHARE:.0%}: size it with g.ofPlay(0.3) "
                                                     '(g.ofPlay(0.42) for fighters)', CUSTOMER['hero_too_big'])
        ph = page.evaluate('() => window.__studio.stats().photos')
        m['photos'] = ph
        if ph['declared'] and ph['loaded'] < ph['declared']:
            bad('photo_not_loaded', f"{ph['declared'] - ph['loaded']} of the customer's {ph['declared']} picture(s) did not load: the file is missing or is not an image")
        # a simple bot, for measures: does the game end, does the score move
        if bot:
            page.evaluate('() => window.__studio.start()')
            status = page.evaluate('([n, s]) => window.__studio.run(n, s)', [60 * 120, _bot(W, H)])
            bs = page.evaluate('() => window.__studio.stats()')
            m['bot'] = {'status': status, 'score': bs['score'], 'seconds': round(bs['time'], 1)}
            if status in ('won', 'lost'):
                page.wait_for_timeout(900)
                es = page.evaluate(_SCREEN)
                m['bot']['end_screen'] = es['shown']
                if not es['shown'] or not es['title'].strip():
                    bad('no_end_screen', f'the game ended ({status}) and its end screen with its words is not shown')
                seen = visual_counter_out_of_range(page.evaluate(_VISUAL_COUNTERS))
                for counter in dict.fromkeys(seen + counter_out_of_range(es['title'] + '\n' + es['text'])):
                    bad('counter_out_of_range', f'the end screen shows "{counter}": a step number past its own total; count the steps from one to the total with one variable')
            m['counters'] = bs.get('counters', [])
            if bs.get('counters_overflow'):
                bad('counter_unchecked', 'the game draws more than 60 different step counters on its canvas; only the first 60 could be checked: draw a counter from one variable, not one string per step')
            for text in m['counters']:
                for counter in counter_out_of_range(text):
                    bad('counter_out_of_range', f'the game draws "{counter}" on its canvas: a step number past its own total; count the steps from one to the total with one variable')
        ph = page.evaluate('() => window.__studio.stats().photos')
        if ph['declared'] and ph['loaded'] == ph['declared'] and ph['draws'] == 0:
            bad('photo_unused', f"the customer gave {ph['declared']} picture(s) to be in the game and the game never draws one: use g.photo(i)" + ("" if page.evaluate(_HAS_ART) else " (for example as Studio.art.character's head)"))
        ar = page.evaluate('() => window.__studio.stats().art')
        m['art'] = ar
        hero, stg = ar['hero'], ar['stages']
        if hero['declared'] and not hero['loaded'] or stg['declared'] and stg['loaded'] < stg['declared']:
            bad('art_not_loaded', 'a picture generated for this game (the hero or a stage background) did not load: the file is missing or is not an image')
        frame = (page.evaluate('() => window.__studio.stats().hud') or {}).get('frame')
        if frame and frame['loaded'] < frame['declared']:
            bad('art_not_loaded', 'the drawn frame of the score or of a health bar did not load: the file is missing or is not an image')
        if hero['declared'] and hero['loaded'] and hero['draws'] == 0:
            bad('art_unused', 'a cartoon hero was generated from the customer\'s picture and the game never draws it visibly (on the canvas, at least 5% of its height): use Studio.art.sprite(c, g.hero(), x, feetY, height)')
        if stg['declared'] and stg['loaded'] == stg['declared'] and stg['draws'] == 0:
            bad('art_unused', 'stage backgrounds were generated for this game and the game never draws one visibly (at least half the canvas width): use Studio.art.backdrop(c, g, g.stage(i))')
        spr = ar.get('sprites') or {'declared': 0, 'loaded': 0, 'drawn': 0}
        if spr['declared'] and spr['loaded'] < spr['declared']:
            missing = sorted(r for r, x in spr.get('roles', {}).items() if x.get('declared') and not x.get('loaded'))
            bad('art_not_loaded', f'a sprite generated for this game did not load ({", ".join(missing[:8])}): the file is missing or is not an image')
        if spr['declared'] and spr['loaded'] == spr['declared'] and spr['drawn'] == 0:
            # enforced: at least one generated sprite is visibly drawn in the probe's play. NOT enforced per role: a boss of the last level may never appear in it
            bad('art_unused', f"{spr['declared']} sprite(s) were drawn by Google for this game and the game never draws one visibly: draw each role with g.drawSprite(c, role, x, feetY, height, opts)")
        if hero['declared'] or stg['declared'] or spr['declared']:
            # generated art is on: the world is meant to be Google's pictures. A WARNING in measures.art_warnings, never a refusal (the owner 2026-12-21; the first step)
            wc = page.evaluate('() => window.__studio.worldCode()')
            m['world_code'] = wc
            if wc['big_rects']:
                m['art_warnings'] = [f"world_drawn_in_code: the game's own draw() filled {wc['big_rects']} large rectangle(s) with code (the largest {wc['largest_share']:.0%} of the screen) while generated art is on: "
                                     'a floor, a wall or a backdrop is a picture from the art studio (g.stage(i), g.drawSprite), not a fillRect']
            # a role the build decided and did not draw (cut by the planner, or named late) that the game still asks for: the kit draws NOTHING for it (no fallback with generated art on).
            # An object the player needs (CRITICAL_ART_KINDS) that is not seen is a gameplay bug: a finding, so a repair round names it, and if it stays the build stops.
            gone = {r: x for r, x in (spr.get('roles') or {}).items() if not x.get('declared') and x.get('fallback')}
            critical = sorted(r for r, x in gone.items() if x.get('kind') in CRITICAL_ART_KINDS)
            if critical:
                bad('art_role_missing', f'the game asks for {", ".join(critical[:8])} and has no picture for it (the planner cut it or it was named late); with generated art on nothing is drawn for a role without a picture, '
                                        'so the player cannot see it: use the roles that have a picture, or drop it from the game')
            m['art_unknown_roles'] = sorted(r for r, x in gone.items() if not x.get('kind'))      # no kind: nobody decided it (a role a change after the build added): builder.FreeProbeExecutor._report blocks it on that road
            minor = sorted(set(gone) - set(critical))
            if minor:
                m['art_warnings'] = [*m.get('art_warnings', []), f'art_role_missing: no picture for {", ".join(minor[:8])}; nothing is drawn for them']
            lay = page.evaluate('() => window.__studio.stats().depth')          # the depth layers of the stages (game_layers): a stage with a layer that did not load is drawn flat, so it is said and never refused
            if lay and lay['loaded'] < lay['declared']:
                m['art_warnings'] = [*m.get('art_warnings', []), f"depth_layer_not_loaded: {lay['declared'] - lay['loaded']} of {lay['declared']} stages with depth are drawn flat: a layer's file is missing or is not an image"]
            # Said apart from art_warnings and art_info: picture_returns.advice reads those two, and a good repair of a picture is not to be refused for a decoration.
            elif lay and lay['seen'] and not lay['last']:
                m['depth_info'] = ['depth_not_drawn: a stage with depth was drawn and its layers were not: the game does not draw it with Studio.art.backdrop']
            elif lay and lay['last'] and lay['most'] < 0.05:          # of the screen's height; an estimate of what a player notices
                m['depth_info'] = [f"depth_near_hidden: the near layer showed at most {lay['most']:.1%} of the screen's height: what the game draws reaches lower"]
            # a role that has an animation sheet and was drawn in the probe's play without the engine ever playing a frame of it: the game draws it some other way (a drawImage of its own), or it
            # never moved. INFO only in step 1 (m['art_info'], never a refusal): the count is what the engine saw, so a role that stood still all the play is listed too
            unplayed = sorted(r for r, x in (spr.get('roles') or {}).items() if x.get('sheets') and x.get('draws') and not x.get('animated'))
            if unplayed:
                m['art_info'] = [f'sheet_not_played: {", ".join(unplayed[:8])} {"has" if len(unplayed) == 1 else "have"} an animation sheet and the probe saw the role drawn but never a frame of its walk: it stood still, or the game draws it without g.drawSprite']
        _save_checks(page, bad, m, W, H, where)
    except Exception as exc:        # noqa: BLE001 -- a probe that broke is a finding, never a pass
        text = str(exc)
        if type(exc).__name__ == 'Error' and 'Page.evaluate:' in text:
            # the game's own code threw inside a step the probe asked for (update or draw): that IS a fact about the game
            bad('page_error', 'the game threw: ' + text.split('Page.evaluate:', 1)[1].strip().splitlines()[0][:300])
        else:
            bad('page_error', f'{PROBE_FAILED}{type(exc).__name__}: {text[:300]}')
    finally:
        ctx.close()
    for e in errors[:4]:
        findings.append({'kind': 'page_error', 'where': where, 'message': e})
    return findings, m


PASSES = (('computer', False, False), ('phone', True, False), ('phone_sideways', True, True))


def serve_dir(directory: str):
    """The game's folder over HTTP on a free local port, as a deployment serves it: from a file:// address the customer's pictures are
    cross-origin and taint the canvas the probe reads. The browser's own request for /favicon.ico is answered 204 (not the game's error)."""
    import functools
    import http.server
    import threading

    class Quiet(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **IMAGE_TYPES}     # as the game's own app.py serves them (omni_prod/game_serve.py)

        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
            else:
                super().do_GET()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_port}/index.html'


# ---- the playtest pass (OMNI_GAME_PLAYTEST, owner's account): what a person sees in the first minute on a phone and the measured probe does not ----
# A game is turned sideways while it plays, tapped fast and pinched. Every answer is INFORMATION: measures['playtest']['info'] holds the findings, they are not in
# `findings`, so they refuse nothing and start no repair round. A pass that could not run says why (status NOT_RUN); it never raises and never claims a pass.
PLAYTEST_RAPID_TAPS = 12                 # taps on the same spot, one every PLAYTEST_TAP_GAP_MS
PLAYTEST_TAP_GAP_MS = 45
PLAYTEST_ZOOM_TOLERANCE = 1.01           # visualViewport.scale above this is a page the player has zoomed
PLAYTEST_MIN_UNIT_RATIO = 0.5            # a screen unit that shrinks to under half after the turn
PLAYTEST_SHOTS = ('open', 'sideways', 'after_taps')   # the pictures kept as evidence of a build (PR3): where the playtest stands when each is taken
PLAYTEST_SHOT_CHARS = 24_000              # one picture's base64 at most: the sandbox keeps the LAST 100,000 characters of stdout, and the result line must come through whole
SHOT_PREFIX = 'OMNI_FREE_GAME_SHOT '
# The feet-against-the-floor measure (the owner's order, 2026-12-21, after his soccer build: the characters stood at the height of the balconies, above the grass).
# .omni/art.json declares, per stage picture, the band of its height where the characters stand (walk_top, walk_bottom: what the request to Google SAYS, nobody measured the
# picture: walk_basis). A hook on drawImage records where each picture is drawn (canvas pixels); the feet of a drawn character picture are the bottom of its rectangle. The keyed hero and
# the sprites are canvases (named canvas:WxH). Only pictures drawn with drawImage are seen: a character the game's code draws itself (a fallback) has no rectangle here. Information only, with its basis in the evidence.
PLAYTEST_FLOOR_TOLERANCE = 0.10        # of the band's height: feet this far outside the band are reported (the declared band is a request, not a measurement)
PLAYTEST_FLOOR_FRESH_MS = 600          # a picture not drawn in this long is not on the screen now
PLAYTEST_FLOOR_ROWS = 6
PLAYTEST_PREFIX = 'OMNI_FREE_GAME_PLAYTEST '        # the pass's own result, on a line of its own AFTER the measurement's result line (2026-12-22)
PLAYTEST_START = 'OMNI_FREE_GAME_PLAYTEST_START'     # printed (flushed) once the measurement is complete: everything after it belongs to the pass
SANDBOX_STEP_SECONDS = 150                          # omni_prod/sandbox_service.py: the browser profile's timeout; the measurement and the pass share it
PLAYTEST_BUDGET_SECONDS = 120                       # seconds from the script's start until the pass is given up (a margin of 30 s for the start and the end of the sandbox)
PLAYTEST_MIN_SECONDS = 15                           # less than this left after the measurement: the pass is not started
PLAYTEST_OP_MS = 8_000                              # one page operation of the pass
_DRAW_HOOK = """(() => { const P = CanvasRenderingContext2D.prototype, orig = P.drawImage; window.__draws = {};
  P.drawImage = function (img, ...a) { try { const cv = typeof HTMLCanvasElement !== 'undefined' && img instanceof HTMLCanvasElement && img !== this.canvas, src = cv ? 'canvas' : img && (img.currentSrc || img.src || '');
    if (src && src.slice(0, 5) !== 'data:' && (cv ? img.width : img.naturalWidth)) { const nw = cv ? img.width : img.naturalWidth, nh = cv ? img.height : img.naturalHeight; let sx = 0, sy = 0, sw = nw, sh = nh, dx, dy, dw, dh;
      if (a.length >= 8) { [sx, sy, sw, sh, dx, dy, dw, dh] = a; } else if (a.length >= 4) { [dx, dy, dw, dh] = a; } else { [dx, dy] = a; dw = nw; dh = nh; }
      const m = this.getTransform(), y0 = m.b * dx + m.d * dy + m.f, y1 = m.b * (dx + dw) + m.d * (dy + dh) + m.f, x0 = m.a * dx + m.c * dy + m.e, x1 = m.a * (dx + dw) + m.c * (dy + dh) + m.e;
      const path = cv ? 'canvas:' + nw + 'x' + nh : decodeURIComponent(new URL(src, location.href).pathname).replace(/^[/]/, '');         // the keyed hero and sprites are canvases: named by their size
      if (Object.keys(window.__draws).length < 60 || window.__draws[path]) window.__draws[path] = { x: Math.min(x0, x1), y: Math.min(y0, y1), w: Math.abs(x1 - x0), h: Math.abs(y1 - y0), sy: sy, sh: sh, nh: nh, ch: this.canvas.height, cw: this.canvas.width, t: performance.now() }; } } catch (e) {}
    return orig.call(this, img, ...a); }; })();"""
_PT_DRAWS = "() => { const now = performance.now(), o = {}; for (const k in (window.__draws || {})) { const d = window.__draws[k]; o[k] = Object.assign({}, d, { age: now - d.t }); } return o; }"


def floor_report(draws: dict, art: dict | None, *, tolerance: float = PLAYTEST_FLOOR_TOLERANCE) -> dict:
    """Where the feet of the drawn characters are against the band of the stage picture that was DECLARED for them (art: .omni/art.json). Pure: draws are the
    hook's rows ({path: {x, y, w, h, sy, sh, nh, ch, age}}). A status says what could not be measured; nothing here is a verdict."""
    stages = [st for st in ((art or {}).get('stages') or []) if isinstance(st, dict) and isinstance(st.get('path'), str)]
    if not stages:
        return {'status': 'no_art', 'reason': 'the game has no generated stage picture declared in .omni/art.json'}
    fresh = {k: d for k, d in (draws or {}).items() if isinstance(d, dict) and d.get('age', 1e9) <= PLAYTEST_FLOOR_FRESH_MS}
    declared = {st['path']: st for st in stages}
    shown = [(k, d) for k, d in fresh.items() if k in declared or any(k.endswith('/' + p) or p.endswith('/' + k) for p in declared)]
    if not shown:
        return {'status': 'no_stage_drawn', 'reason': 'no declared stage picture was drawn with drawImage in the last moments'}
    path, back = max(shown, key=lambda kd: kd[1]['w'] * kd[1]['h'])
    st = declared.get(path) or next(declared[p] for p in declared if path.endswith('/' + p) or p.endswith('/' + path))
    try:
        top, bottom = float(st['walk_top']), float(st['walk_bottom'])
    except (KeyError, TypeError, ValueError):
        return {'status': 'no_band', 'reason': 'the stage picture declares no walk_top / walk_bottom'}
    if not (0 <= top < bottom <= 1) or not back.get('sh') or not back.get('nh') or back['h'] <= 0:
        return {'status': 'no_band', 'reason': 'the declared band or the drawn rectangle is not usable'}

    def to_screen(frac: float) -> float:              # a fraction of the picture's height -> a canvas pixel row, whatever part of the picture the game drew
        return back['y'] + ((frac * back['nh'] - back['sy']) / back['sh']) * back['h']
    band_top, band_bottom = to_screen(top), to_screen(bottom)
    height = band_bottom - band_top
    ch = float(back.get('ch') or 0) or 1.0
    rows, above, below = [], 0, 0
    for k, d in fresh.items():
        if k == path or k in declared or not (0.04 * ch <= d['h'] <= 0.6 * ch):
            continue
        feet = d['y'] + d['h']
        off = (feet - band_top) / height if feet < band_top else (feet - band_bottom) / height if feet > band_bottom else 0.0
        where = 'above' if feet < band_top - tolerance * height else 'below' if feet > band_bottom + tolerance * height else 'in'
        above += where == 'above'
        below += where == 'below'
        rows.append({'picture': k[-80:], 'where': where, 'feet_of_canvas': round(feet / ch, 3), 'off_band': round(off, 3)})
    rows.sort(key=lambda r: (r['where'] == 'in', -abs(r['off_band'])))
    return {'status': 'measured', 'stage': path[-80:], 'band_of_canvas': [round(band_top / ch, 3), round(band_bottom / ch, 3)], 'basis': st.get('walk_basis'),
            'characters': len(rows), 'above': above, 'below': below, 'rows': rows[:PLAYTEST_FLOOR_ROWS]}


_PT_STATE = """() => { const v = window.visualViewport, S = window.__studio, w = S.world(), st = S.stats(), d = S.declared(), r = document.getElementById('game').getBoundingClientRect();
  return { scale: v ? v.scale : 1, iw: innerWidth, ih: innerHeight, sx: scrollX, sy: scrollY, W: w.W, H: w.H, s: w.s, status: st.status, frames: st.frames,
           cw: r.width, ch: r.height, tracked: d.tracked, play: d.play }; }"""


def _pt_where(page) -> tuple[float, float]:
    """A spot a finger would press: the middle of the first visible on-screen button, else the middle of the canvas."""
    rects = page.evaluate(_CONTROL_RECTS)
    for r in rects:
        if r['visible']:
            return _to_screen(page, [(r['x'], r['y'])])[0]
    box = page.evaluate(_CANVAS_BOX)
    return box['cw'] / 2, box['ch'] / 2


def playtest(browser, url: str, art: dict | None = None) -> dict:
    out = {'status': 'done', 'info': [], 'measures': {}}

    def note(kind: str, message: str) -> None:
        out['info'].append({'kind': kind, 'message': message})
    ctx = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True, device_scale_factor=1)
    page = ctx.new_page()
    page.set_default_timeout(PLAYTEST_OP_MS)
    errors: list[str] = []
    page.on('pageerror', lambda e: errors.append(str(e)[:300]))
    page.on('console', lambda m: errors.append(m.text[:300]) if m.type == 'error' else None)
    has_art = bool(isinstance(art, dict) and art.get('stages'))
    if has_art:
        page.add_init_script(_DRAW_HOOK)             # only a game with generated stage pictures is hooked: a game without them is played exactly as before

    def floor(label: str) -> None:
        """The feet against the declared floor band, where this phase left the game: measures only, one information line when feet are outside the band."""
        if not has_art:
            return
        rep = floor_report(page.evaluate(_PT_DRAWS), art)
        out['measures'].setdefault('floor', {})[label] = rep
        if rep.get('status') == 'measured' and (rep['above'] or rep['below']):
            worst = next(r for r in rep['rows'] if r['where'] != 'in')
            note('feet_outside_floor_band', f"{label}: {rep['above']} character picture(s) have their feet above and {rep['below']} below the floor band of the stage picture "
                                           f"({worst['picture']}: {worst['off_band']:+.2f} band heights); the band is {rep.get('basis') or 'declared'}")

    def snap(name: str) -> None:
        """One JPEG of the screen as the player has it, small enough to travel (PLAYTEST_SHOT_CHARS); one that cannot be made small enough is said, not dropped silently."""
        import base64
        try:
            for quality in (50, 30, 15):
                data = base64.b64encode(page.screenshot(type='jpeg', quality=quality, full_page=False)).decode()
                if len(data) <= PLAYTEST_SHOT_CHARS:
                    out.setdefault('shots', {})[name] = data
                    return
            out['measures'].setdefault('shots_skipped', []).append(f'{name}: more than {PLAYTEST_SHOT_CHARS} characters at JPEG quality 15')
        except Exception as exc:        # noqa: BLE001 -- a picture that was not taken is said, and never decides the pass
            out['measures'].setdefault('shots_skipped', []).append(f'{name}: {type(exc).__name__}: {str(exc)[:120]}')
    try:
        page.goto(url, wait_until='load')
        page.wait_for_timeout(350)
        if not page.evaluate('() => !!(window.Studio && window.__studio)'):
            return {'status': 'NOT_RUN', 'reason': 'the page has no running Studio game', 'info': [], 'measures': {}}
        page.evaluate('() => window.__studio.start()')
        page.wait_for_timeout(1500)
        snap('open')
        floor('open')
        before = page.evaluate(_PT_STATE)
        out['measures']['before'] = {k: before[k] for k in ('W', 'H', 's', 'scale', 'status')}
        # 1. turned sideways while it plays, and back
        for label, vp in (('sideways', PHONE_SIDEWAYS), ('upright_again', PHONE)):
            page.set_viewport_size(vp)
            page.wait_for_timeout(700)
            f0 = page.evaluate('() => window.__studio.stats().frames')
            page.wait_for_timeout(400)
            now = page.evaluate(_PT_STATE)
            out['measures'][label] = {k: now[k] for k in ('W', 'H', 's', 'scale', 'status', 'cw', 'ch')}
            if label == 'sideways':
                snap('sideways')
                floor('sideways')
            if before['status'] == 'playing' and now['status'] == 'playing' and now['frames'] <= f0:
                note('frozen_after_turn', f'the game stopped drawing after the phone turned ({label})')
            if now['scale'] > PLAYTEST_ZOOM_TOLERANCE:
                note('zoomed_after_turn', f"the page is zoomed to {now['scale']:.2f} after the phone turned ({label})")
            turned_cover = (now['cw'] * now['ch']) / max(1.0, now['iw'] * now['ih'])
            if turned_cover < MIN_AREA:
                note('canvas_not_refit_after_turn', f"the canvas covers {turned_cover:.0%} of the window after the phone turned ({label}); at least {MIN_AREA:.0%}")
            world = (now['W'] * now['s']) * (now['H'] * now['s']) / max(1.0, now['iw'] * now['ih'])
            if world < MIN_AREA:
                note('world_not_refit_after_turn', f"the game's world fills {world:.0%} of the window after the phone turned ({label}); at least {MIN_AREA:.0%}")
            for t in now['tracked']:
                x, y = t.get('x'), t.get('y')
                if isinstance(x, (int, float)) and isinstance(y, (int, float)) and (x < 0 or x > now['W'] or y < 0 or y > now['H']):
                    note('tracked_outside_after_turn', f"something the game declared (g.track) is at {x:.0f},{y:.0f}, outside the {now['W']:.0f} x {now['H']:.0f} world after the phone turned ({label})")
                    break
            if before['s'] > 0 and now['s'] / before['s'] < PLAYTEST_MIN_UNIT_RATIO:
                note('units_shrink_after_turn', f"one world unit is {now['s'] / before['s']:.0%} of its size before the turn ({label}): what the game draws in units gets that much smaller")
        # 2. tapped fast on the same spot, then pinched
        base = page.evaluate(_PT_STATE)
        x, y = _pt_where(page)
        for _ in range(PLAYTEST_RAPID_TAPS):
            page.touchscreen.tap(x, y)
            page.wait_for_timeout(PLAYTEST_TAP_GAP_MS)
        page.wait_for_timeout(300)
        taps = page.evaluate(_PT_STATE)
        out['measures']['after_taps'] = {k: taps[k] for k in ('scale', 'iw', 'ih', 'sx', 'sy')}
        snap('after_taps')
        if taps['scale'] > PLAYTEST_ZOOM_TOLERANCE:
            note('zoomed_after_rapid_taps', f"{PLAYTEST_RAPID_TAPS} quick taps on one spot left the page zoomed to {taps['scale']:.2f}")
        if taps['sx'] != base['sx'] or taps['sy'] != base['sy']:
            note('scrolled_after_rapid_taps', f"the page scrolled to {taps['sx']:.0f},{taps['sy']:.0f} after quick taps")
        try:
            cdp = ctx.new_cdp_session(page)
            cdp.send('Input.synthesizePinchGesture', {'x': taps['iw'] / 2, 'y': taps['ih'] / 2, 'scaleFactor': 2.0, 'relativeSpeed': 600})
            page.wait_for_timeout(400)
            pinch = page.evaluate(_PT_STATE)
            out['measures']['after_pinch'] = {'scale': pinch['scale']}
            if pinch['scale'] > PLAYTEST_ZOOM_TOLERANCE:
                note('zoomed_after_pinch', f"a two-finger pinch zoomed the page to {pinch['scale']:.2f}")
        except Exception as exc:        # noqa: BLE001 -- no pinch in this browser: say so, never read it as a pass
            out['measures']['after_pinch'] = {'not_run': f'{type(exc).__name__}: {str(exc)[:160]}'}
        for e in errors[:3]:
            note('page_error_during_playtest', e)
    except Exception as exc:            # noqa: BLE001 -- a pass that broke is NOT_RUN, never a finding about the game and never a pass
        return {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {str(exc)[:300]}', 'info': out['info'], 'measures': out['measures']}
    finally:
        ctx.close()
    return out


def _playtest_safely(browser, url: str, art: dict | None) -> dict:
    """playtest() never decides the build: whatever it raises (a browser that cannot open a context, a context that cannot be closed) is one information line and a NOT_RUN, never an error of the probe."""
    try:
        return playtest(browser, url, art)
    except Exception as exc:            # noqa: BLE001 -- information only: a pass that broke is said, and the verdict of the build is the one it had without the pass
        message = f'{type(exc).__name__}: {str(exc)[:200]}'
        return {'status': 'NOT_RUN', 'reason': message, 'info': [{'kind': 'playtest_error', 'message': message}], 'measures': {}}


def _read_art(directory: str) -> dict | None:
    """.omni/art.json next to the page (the stages' declared walkways), or None: a game without it is not measured against a floor."""
    try:
        data = json.loads((Path(directory) / '.omni' / 'art.json').read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def probe_dir(directory: str, *, launch=None, passes: tuple = (), bot: bool = True, play: bool = False, on_measured=None) -> dict:
    """Play the page in `directory` on every pass (or only the named ones). A game with pictures next to it is served over HTTP."""
    server, url = None, (Path(directory) / 'index.html').resolve().as_uri()
    if (Path(directory) / 'assets').is_dir():
        server, url = serve_dir(directory)
    try:
        with _chromium()() as p:
            browser = (launch or _launch)(p)
            try:
                findings, measures = [], {}
                for where, phone, sideways in PASSES:
                    if passes and where not in passes:
                        continue
                    f, m = _run(browser, url, phone=phone, sideways=sideways, where=where, bot=bot)
                    findings += f
                    measures[where] = m
                skip = on_measured({'ok': not findings, 'findings': findings, 'measures': measures}) if (play and on_measured) else None   # the measurement is complete: the caller may print it now
                if play and skip:
                    measures['playtest'] = {'status': 'NOT_RUN', 'reason': str(skip)[:300], 'info': [], 'measures': {}}
                elif play:
                    measures['playtest'] = _playtest_safely(browser, url, _read_art(directory))         # information only: never in `findings`
            finally:
                browser.close()
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
    return {'ok': not findings, 'findings': findings, 'measures': measures}


# A counter is a STEP WORD, then two whole numbers of at most three digits around a slash or "of"/"out of"/"מתוך"/"עד": "stage 3 / 2", "הגעת לשלב 3 / 2.", "גל 5 מתוך 1".
# Dates ("31/12") and scores ("Score 150/100") carry no step word, so they are not counters. Direction marks (LRM, RLM, the isolates) are not text.
_BIDI_MARKS = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_STEP_WORD = (r'(?:[\u05d5\u05d4\u05d1\u05dc\u05db\u05de\u05e9]{0,2})?'
              r'(?:stage|level|wave|round|lap|chapter|step|part|lv|\u05e9\u05dc\u05d1|\u05e8\u05de\u05d4|\u05d2\u05dc|\u05e1\u05d9\u05d1\u05d5\u05d1|\u05de\u05d7\u05d6\u05d5\u05e8|\u05e4\u05e8\u05e7|\u05de\u05e9\u05d9\u05de\u05d4|\u05e7\u05e8\u05d1)')
_COUNTER = re.compile(r'(?<![\w\u0590-\u05ff])' + _STEP_WORD + r'[\s:.\-]*(\d{1,3})\s*(?:/|of|out of|\u05de\u05ea\u05d5\u05da|\u05e2\u05d3)\s*(\d{1,3})(?!\d|\s*/\s*\d|\.\d)', re.I)


def counter_out_of_range(text: str) -> list[str]:
    """The "step N / M" counters in a text whose N is past M ("stage 3 / 2", an owner's first build, 2026-12-15). M of 0 is not a total. Only the LOGICAL
    text is read here; what a player SEES under right-to-left text is measured in the page (_VISUAL_COUNTERS), because a spaced slash flips there."""
    clean = _BIDI_MARKS.sub('', text or '')
    return [f'{a} / {b}' for a, b in _COUNTER.findall(clean) if int(b) >= 1 and int(a) > int(b)]


def visual_counter_out_of_range(rows: list) -> list[str]:
    """Rows from _VISUAL_COUNTERS: the numbers as the player sees them from left to right. A step word before them, and the left number past the right one, is a finding."""
    out = []
    for r in rows or []:
        left, right = (r['a'], r['b']) if r['left_first'] else (r['b'], r['a'])
        if _COUNTER.search(_BIDI_MARKS.sub('', r['context']) + f' {left} / {right}') and int(right) >= 1 and int(left) > int(right):
            out.append(f'{left} / {right}')
    return out


# The brief's own words. Hebrew words are anchored: no Hebrew letter before (but up to two prefix letters: ב ל ה ו כ מ ש) and none after, so "לוחצים על המסך" (press the screen),
# "משחק חצים" (an archery game) and "קשת וחצים" (a bow and arrows) are not a joystick; "arrows" count only as controls (keys, buttons, direction arrows, "arrows to move").
# A NEGATED mention is not judged (the customer said they do not want one): see _negated_before below for what counts.
_HEB = '\u05d0-\u05ea'
_APOS = "['\u2019\u05f3\u05f4\u02bc`]?"
_HEB_PRE = rf'(?<![{_HEB}])[\u05d1\u05dc\u05d4\u05d5\u05db\u05de\u05e9]{{0,2}}'
_NOT_HEB_AFTER = rf'(?![{_HEB}])'
_STICK_WORDS = re.compile(
    rf"(?<![a-z])(?:joy[\s-]?sticks?|d[\s-]?pads?|thumb ?sticks?)(?![a-z])|{_HEB_PRE}\u05d2{_APOS}\u05d5\u05d9\u05e1\u05d8\u05d9\u05e7(?:\u05d9\u05dd)?{_NOT_HEB_AFTER}", re.I)
_ARROW_WORDS = re.compile(
    rf"(?<![a-z])(?:direction(?:al)?\s+(?:pads?|buttons?|keys)|arrow\s+(?:pads?|buttons?|keys)|arrows?\s+to\s+move|move(?:s|ment)?\s+with\s+(?:the\s+)?arrows?|on-?screen\s+arrows?"
    rf"|arrows?\s+on\s+(?:the\s+)?screen)(?![a-z])"
    rf"|{_HEB_PRE}(?:\u05db\u05e4\u05ea\u05d5\u05e8\u05d9?|\u05d7\u05d9\u05e6\u05d9)\s+\u05db\u05d9\u05d5\u05d5\u05df{_NOT_HEB_AFTER}"
    rf"|{_HEB_PRE}(?:\u05de\u05e7\u05e9\u05d9|\u05db\u05e4\u05ea\u05d5\u05e8\u05d9|\u05dc\u05d7\u05e6\u05e0\u05d9)\s+\u05d4?(?:\u05d7\u05e6\u05d9\u05dd|\u05d7\u05d9\u05e6\u05d9\u05dd){_NOT_HEB_AFTER}", re.I)
_WORD_EDGE = rf"(?<![\w{_HEB}])"
_WORD_END = rf"(?![\w{_HEB}])"
_CLAUSE_BREAK = re.compile(r"[.!?;:,\n\u2014]")
_TOKEN = re.compile(rf"[\w{_HEB}]+(?:['\u2019][\w{_HEB}]+)?")
# A negator counts only when it stands DIRECTLY before the word: at most three filler words between ("לא רוצה ג'ויסטיק", "בלי שום ג'ויסטיק", "I don't want a joystick"). Any other word in between
# ("לא קשה לילדים עם ג'ויסטיק", "no ads and a joystick", "I do not mind a joystick", "a non-stop runner with a joystick") ends the negation: the brief asks for it. A second word joined to a negated
# one by "או" / "or" / a comma ("בלי ג'ויסטיק או כפתורי כיוון", "no joystick, d-pad") is negated too. When in doubt the request is judged: an unrecognised negation costs only a joystick the
# customer refused, a skipped request leaves a game without its control. Known gap: a negation AFTER the word ("ג'ויסטיק? לא, רק נגיעה") is still judged.
_NEGATOR_WORDS = frozenset("""\u05dc\u05d0 \u05d5\u05dc\u05d0 \u05d1\u05dc\u05d9 \u05d5\u05d1\u05dc\u05d9 \u05dc\u05dc\u05d0 \u05d5\u05dc\u05dc\u05d0 \u05d1\u05dc\u05d0 \u05d5\u05d1\u05dc\u05d0 \u05d0\u05d9\u05df \u05d5\u05d0\u05d9\u05df
    no not without never nor neither don't dont doesn't didn't isn't aren't won't can't cannot""".split())
_FILLER_WORDS = frozenset("""\u05e8\u05d5\u05e6\u05d4 \u05e8\u05d5\u05e6\u05d9\u05dd \u05e8\u05d5\u05e6\u05d5\u05ea \u05e6\u05e8\u05d9\u05da \u05e6\u05e8\u05d9\u05db\u05d4 \u05e6\u05e8\u05d9\u05db\u05d9\u05dd \u05e6\u05e8\u05d9\u05db\u05d5\u05ea
    \u05e6\u05d5\u05e8\u05da \u05d7\u05d9\u05d9\u05d1 \u05d7\u05d9\u05d9\u05d1\u05d9\u05dd \u05e9\u05d9\u05d4\u05d9\u05d4 \u05e9\u05d9\u05d4\u05d9\u05d5 \u05e9\u05ea\u05d4\u05d9\u05d4 \u05e9\u05d5\u05dd \u05d0\u05e3 \u05d1\u05db\u05dc\u05dc \u05d0\u05e4\u05d9\u05dc\u05d5 \u05dc\u05d9 \u05dc\u05e0\u05d5 \u05d0\u05ea \u05db\u05dc
    a an any the to for want wants wanted need needs use have having get there be add adding""".split())
_CONNECTORS = re.compile(r"\s*(?:\u05d0\u05d5|or|nor)\s+", re.I)          # only these carry a negation from one word to the next; a bare comma, "and", "also", "instead", "only" do not


def _negated_before(clause: str) -> bool:
    """Does a negator stand directly before the end of `clause`, with at most three filler words between?"""
    words = [w.lower().replace('\u2019', "'") for w in _TOKEN.findall(clause)]
    skipped = 0
    while words and skipped < 3 and words[-1] in _FILLER_WORDS:
        words.pop()
        skipped += 1
    return bool(words) and words[-1] in _NEGATOR_WORDS


def _wanted(request: str) -> tuple[bool, bool]:
    """(asks for a stick, asks for direction buttons or arrows): the words of the brief that are not negated."""
    text = request or ''
    found = sorted([(m.start(), m.end(), 'stick') for m in _STICK_WORDS.finditer(text)] + [(m.start(), m.end(), 'arrows') for m in _ARROW_WORDS.finditer(text)])
    wants, previous = {'stick': False, 'arrows': False}, None          # previous: (end, negated) of the word before this one
    for start, end, kind in found:
        head = text[:start]
        negated = _negated_before(head[max((b.end() for b in _CLAUSE_BREAK.finditer(head)), default=0):])
        if not negated and previous and previous[1] and _CONNECTORS.fullmatch(text[previous[0]:start]):
            negated = True
        if not negated:
            wants[kind] = True
        previous = (end, negated)
    return wants['stick'], wants['arrows']


def missing_move_control(request: str, result: dict) -> list[dict]:
    """A WORD CHECK on the brief that FAILS the step (the model is then asked to add the control): the customer asked for a joystick / D-pad, or for direction buttons / arrow keys,
    and the game, played on a phone, shows no on-screen movement control. A joystick or D-pad asks for a visible stick or a direction pad; direction buttons or arrows are also met
    by left/right buttons. A word match can be wrong, which is why the words are anchored and a negated mention is not judged. Returns the findings to add (empty when nothing is missing)."""
    wants_stick, wants_arrows = _wanted(request)
    if not (wants_stick or wants_arrows):
        return []
    out = []
    for where, m in (result.get('measures') or {}).items():
        c = (m or {}).get('controls')
        if c is None:
            continue
        shown = (c['move'] == 'stick' and c['stick_visible']) or c['move'] == 'dpad' or (not wants_stick and c['move'] == 'lr')
        if not shown:
            out.append({'kind': 'missing_move_control', 'where': where, 'message': 'the brief asks for a joystick or direction buttons and the game shows no on-screen movement control on a phone: '
                        "set controls: { move: 'stick' } (a joystick, shown at the bottom left at rest) or { move: 'dpad' } (direction buttons)"})
    return out


def probe_html(html: str, *, launch=None, files: dict | None = None, passes: tuple = (), bot: bool = True, play: bool = False) -> dict:
    """`files` are the other files of the game ({'assets/148ai-photo-1.jpg': bytes}), written next to the page so its pictures load as they will."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in (files or {}).items():
            target = (Path(d) / name).resolve()
            if Path(d).resolve() not in target.parents:
                raise ValueError(f'free_probe: {name!r} is outside the game')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return probe_dir(d, launch=launch, passes=passes, bot=bot, play=play)


_GAME_CODE = "() => { const s = document.scripts; return s.length ? s[s.length - 1].textContent : ''; }"
_SAVE_CALL = re.compile(r'\.\s*save\s*\(\s*[^)\s]')          # g.save(key, value): c.save() of the canvas has no arguments
_LOAD_CALL = re.compile(r'\.\s*load\s*\(\s*[^)\s]')
SAVE_PROBE_KEY = '__probe'


def _code_words(code: str) -> str:
    """The game's code without block comments, line comments and the inside of quoted texts: a sentence the player reads is not a call."""
    code = re.sub(r'/\*.*?\*/', ' ', code, flags=re.S)
    code = re.sub(r'(?m)^\s*//.*$|(?<=[;{}\s])//[^\n]*$', ' ', code)
    return re.sub(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", "''", code)


def _save_checks(page, bad, m: dict, W: float, H: float, where: str) -> None:
    """Progress on the device, on the real kit path. Runs on the computer pass only (one reload), and the kit's own round trip only for a game that
    calls g.save or g.load, so a game that has nothing to save is played exactly as before. Findings: save_rejected, save_never_loaded, save_not_restored.
    (save_missing, the brief's own words against these measures, is added by missing_save.)"""
    if where != 'computer':
        return
    st = page.evaluate('() => window.__studio.stats().save')
    code = _code_words(page.evaluate(_GAME_CODE) or '')
    static = {'save': bool(_SAVE_CALL.search(code)), 'load': bool(_LOAD_CALL.search(code))}
    m['save'] = {'static_save': static['save'], 'static_load': static['load'], 'calls': {k: st[k] for k in ('saves', 'loads', 'hits', 'rejected')}, 'round_trip': 'not_needed'}
    if st['rejected']:
        bad('save_rejected', f"{st['error']} ({st['rejected']} refused call(s)): the progress was NOT saved")
    if not (static['save'] or static['load'] or st['saves'] or st['loads']):
        return
    page.evaluate('() => window.__studio.persist(true)')           # from here the plays write to the device's own entry
    page.evaluate('() => window.__studio.start()')
    page.evaluate('([n, s]) => window.__studio.run(n, s)', [60 * 120, _bot(W, H)])
    s1 = page.evaluate('() => window.__studio.stats().save')
    proof = page.evaluate("() => window.__studio.saveProof('write')")
    before_reload = json.loads(page.evaluate('() => window.__studio.savedText()'))             # what the device holds the moment before the page is opened again
    before_reload.pop(SAVE_PROBE_KEY, None)
    page.reload(wait_until='load')
    page.wait_for_timeout(350)
    if not page.evaluate('() => !!(window.Studio && window.__studio)'):
        bad('save_not_restored', 'after a reload of the page the game did not start again')
        return
    kept = set(page.evaluate('() => window.__studio.stats().save.keys'))
    on_device = json.loads(page.evaluate('() => window.__studio.savedText()'))          # what the device held when the page came back, before any new play
    on_device.pop(SAVE_PROBE_KEY, None)
    page.evaluate('() => window.__studio.start()')
    page.evaluate('([n, s]) => window.__studio.run(n, s)', [120, []])
    s2 = page.evaluate('() => window.__studio.stats().save')
    back = page.evaluate("() => window.__studio.saveProof('read')")
    m['save'].update({'calls_in_play': {k: s1[k] for k in ('saves', 'loads', 'hits', 'rejected')}, 'keys_saved': sorted(k for k in s1['keys'] if k != SAVE_PROBE_KEY),
                      'keys_after_reload': sorted(k for k in kept if k != SAVE_PROBE_KEY), 'calls_after_reload': {k: s2[k] for k in ('saves', 'loads', 'hits', 'rejected')},
                      'kit_round_trip': 'skipped' if not proof['ok'] else ('restored' if back['value'] == proof['want'] else 'lost')})
    if proof['ok'] and back['value'] != proof['want']:
        bad('save_not_restored', 'the kit saved a value, the page was reloaded and this browser did not give it back: what the game saves could not survive a reload here')
    if s1['saves'] == 0:
        m['save']['round_trip'] = 'the game never called g.save in the probe\'s play: only the kit\'s own round trip was proven'
        if static['save'] and not static['load']:
            bad('save_never_loaded', 'the game calls g.save and never g.load: what it saves can never come back (load it in init and show it)')
        return
    m['save']['round_trip'] = 'proven' if (s2['hits'] and not (set(s1['keys']) - {SAVE_PROBE_KEY} - kept)) else 'failed'
    if s2['loads'] == 0:
        bad('save_never_loaded', 'the game saved ' + ', '.join(sorted(k for k in s1['keys'] if k != SAVE_PROBE_KEY)) + ' and, after a reload, never called g.load: load it in init and show it')
    elif set(s1['keys']) - {SAVE_PROBE_KEY} - kept:
        bad('save_not_restored', 'after a reload these saved keys were gone: ' + ', '.join(sorted(set(s1['keys']) - {SAVE_PROBE_KEY} - kept)))
    elif s2['hits'] == 0:
        bad('save_not_restored', 'the game saved ' + ', '.join(sorted(k for k in s1['keys'] if k != SAVE_PROBE_KEY)) + ' and, after a reload, none of its g.load calls found a saved value: load with the same key you saved')
    else:
        # it loaded what it saved: does the game USE it? A start on the device's saved state is compared with a start on a blank device (the same seed, nothing reaches the device): the same
        # picture at the start and after two seconds means the game threw the loaded state away (init loads and then overwrites it). It is only judged when the two can be told apart: when what is
        # saved equals what the game itself saves on a blank device (a season still at round 1) AND the page's own opening did not change it, the check is skipped, never guessed. A state that the game shows only after a press IS judged: the prompt tells the model to show the loaded state on the first screen.
        shown = on_device

        def look(text):
            page.evaluate('() => window.__studio.freeze(true)')
            page.evaluate('(t) => window.__studio.useSaved(t)', text)
            page.evaluate('() => window.__studio.start()')
            page.evaluate('() => window.__studio.run(0, [])')
            first = page.evaluate('() => window.__studio.hash()')
            texts = [page.evaluate('() => window.__studio.savedText()')]
            page.evaluate('() => window.__studio.run(120, [])')
            texts.append(page.evaluate('() => window.__studio.savedText()'))
            return (first, page.evaluate('() => window.__studio.hash()')), [json.loads(t) for t in texts]
        on_saved, saved_texts = look(json.dumps(shown))
        on_blank, blank_saves = look('{}')
        for t in blank_saves:
            t.pop(SAVE_PROBE_KEY, None)
        if s2['recovered']:
            pass                                             # init threw on the saved state: reported below as save_init_failed; the two starts are not comparable
        elif shown != before_reload and shown in blank_saves:
            # opening the page rewrote the saved progress to what the game saves on a blank device (a season that starts again at round 1 on every visit): the player's progress is lost on load
            m['save']['round_trip'] = 'failed'
            bad('save_not_restored', 'the game overwrote the saved progress when the page opened (what the device held before: ' + json.dumps(before_reload, ensure_ascii=False)[:120] + '): it must keep what g.load returns, not start again')
        elif shown in blank_saves:
            m['save']['round_trip'] = 'not_distinguishable'  # unchanged by the page and equal to what the game saves on a blank device: no claim either way
        else:
            m['save']['start_differs_on_saved_state'] = on_saved != on_blank
            after_start = saved_texts[1]                     # what the game holds after two seconds of play from the saved state
            for t in saved_texts:
                t.pop(SAVE_PROBE_KEY, None)
            if on_saved == on_blank:
                m['save']['round_trip'] = 'failed'
                bad('save_not_restored', 'the game loads what it saved and then starts exactly as on a device with nothing saved: it throws the loaded state away (a later line of init overwrites it); start from what g.load returned')
            elif after_start != shown and after_start in blank_saves:
                # the first frame shows the loaded progress and then the game writes a blank save back (a reset in the first step or a timer of the first second): the loaded progress is lost
                m['save']['round_trip'] = 'failed'
                bad('save_not_restored', 'the game overwrote the saved progress right after it started (after two seconds it holds what a blank start holds: ' + json.dumps(after_start, ensure_ascii=False)[:120] + '): keep what g.load returned')
    if s2['recovered']:
        m['save']['round_trip'] = 'failed'
        bad('save_init_failed', "the game's init threw on its own saved data after a reload (" + (s2['init_error'] or 'no message') + '): a player who comes back with that save gets the game from its defaults. '
            'Read what g.load returns defensively (give it the full current shape as the fallback) and fix the line that threw; the saved entry is left on the device')


# What counts as the brief asking the game to keep the PLAYER's progress on the device. A word of keeping alone is not an ask ("the goalkeeper saves penalties", "save the princess", "save the world in
# 10 levels", "remember: the league has 14 teams", "a save point"): the keeping must be of progress, of a season or a league that is the player's, or of where the player stopped. Four families of
# patterns (English, Hebrew, Arabic, "where I left off"); a NEGATED keeper ("without saving progress", "בלי לשמור התקדמות") is not an ask (_negated_before, and the Arabic negators below). A brief in other
# words passes unjudged: the check can miss, which is cheaper than failing a build for a game nobody asked to save.
_EN_VERB = r"(?:sav(?:e|es|ed|ing)|stor(?:e|es|ed|ing)|keep(?:s|ing)?|remember(?:s|ed|ing)?|persist(?:s|ed|ing)?|retain(?:s|ed|ing)?)"
_EN_DET = r"(?:(?:my|your|their|his|her|the|a|all|each|every|player'?s?|the\s+player'?s?|user'?s?)\s+){0,2}"
_EN_OWN = r"(?:my|your|their|his|her|player'?s?|the\s+player'?s?|each\s+player'?s?|user'?s?)\s+"
_EN_STRONG = r"(?:(?:game\s+)?progress|game\s+state|state\s+of\s+the\s+game|(?:league\s+)?standings|achievements?|profile|stats|statistics|(?:game\s+)?data|levels?\s+(?:completed|reached|passed|cleared))"
_EN_WEAK = r"(?:season|league|career|levels?|stages?|(?:league\s+)?table)"
_EN_DEVICE = r"(?:on|in|to)\s+(?:the\s+|my\s+|their\s+|your\s+|a\s+)?(?:device|phone|browser|local\s*storage)"
_EN_ASKS = (
    rf"(?<![\w']){_EN_VERB}\s+{_EN_DET}{_EN_STRONG}(?![\w])",                                                  # "save my progress", "keeps the progress between visits"
    rf"(?<![\w']){_EN_VERB}\s+{_EN_OWN}(?:\w+\s+)?{_EN_WEAK}(?![\w])",                                          # "save my league", "remember your season" (a possessive: "save the league" is a story)
    rf"(?<![\w'])keep(?:s|ing)?\s+track\s+of\s+{_EN_DET}(?:\w+\s+){{0,2}}?(?:{_EN_STRONG}|{_EN_WEAK})(?![\w])",  # "keep track of my league standings"
    rf"(?<![\w])(?:{_EN_STRONG}|{_EN_WEAK})\s+(?:is|are|gets?|should\s+be|must\s+be|will\s+be|needs?\s+to\s+be|has\s+to\s+be|be|should|must|will|needs?\s+to|has\s+to)\s+(?:be\s+)?(?:automatically\s+)?(?:saved|stored|kept|remembered|persist(?:ed)?|carr(?:y|ied)\s+over)(?![\w])"
    rf"(?:\s+{_EN_DEVICE}|\s+between\s+(?:visits|sessions|plays)|\s+locally|\s+automatically|(?=[\s.,;!?]|$))",
    rf"(?<![\w])(?:saved?|stored?|kept)\s+{_EN_DEVICE}(?![\w])|(?<![\w])(?:save|store)s?\s+(?:locally|on\s+(?:the\s+)?device)(?![\w])",   # "saved on the device"
    r"(?<![\w])(?:continue|resume|pick\s+up|carry\s+on|saves?|remembers?)\s+(?:from\s+)?where\s+(?:i|you|they|we|the\s+player|a\s+player|users?)\s+(?:left|stopped)(?:\s+off)?(?![\w])",
)
_HEN = r"ה?(?:התקדמות|עונות|עונה|ליגה|קריירה|שלבים|שלב|הישגים|מצב\s+המשחק|טבלה|דירוג|נתונים|תוצאות|מחזורים|מחזור|רמות|רמה)"
_HE_ASKS = (
    rf"{_HEB_PRE}(?:שמירת|שמירה\s+של|שמירה)\s+{_HEN}{_NOT_HEB_AFTER}",                                          # "שמירת התקדמות", "שמירת שלבים שעברתי" ("שמירה על הכדור" is a guard)
    rf"{_HEB_PRE}{_HEN}{_NOT_HEB_AFTER}\s+(?:[{_HEB}]+\s+){{0,2}}?(?:נשמר(?:ת|ים|ות)?|תישמר(?:ו)?|יישמר(?:ו)?|ישמרו)(?![{_HEB}])",          # "התקדמות נשמרת", "העונה נשמרת"
    rf"{_HEB_PRE}(?:לשמור|ישמור|תשמור|ישמרו)\s+(?:(?:לי|לנו|להם)\s+)?(?:את\s+)?{_HEN}{_NOT_HEB_AFTER}",
    rf"{_HEB_PRE}(?:שומר|שומרת|שומרים)\s+את\s+{_HEN}{_NOT_HEB_AFTER}",                                          # "שומר" alone is a goalkeeper or a guard: only with its object "את ה..."
    rf"{_HEB_PRE}(?:לזכור|יזכור|תזכור|זוכר|זוכרת)\s+(?:את\s+)?(?:{_HEN}{_NOT_HEB_AFTER}|באיזה\s+(?:שלב|רמה|מחזור)|איפה|מאיפה)",
    rf"{_HEB_PRE}(?:להמשיך|ממשיכים|ממשיך|המשך)\s+מ(?:איפה|המקום)\s+ש(?:עצר|הפסק)[{_HEB}]*",
    rf"{_HEB_PRE}(?:להמשיך|נמשיך|ממשיכים)\s+את\s+{_HEN}{_NOT_HEB_AFTER}(?:\s+[{_HEB}]+){{0,2}}\s+אחר\s+כך",                                  # "שיהיה אפשר להמשיך את העונה אחר כך"
    rf"{_HEB_PRE}(?:נשמר(?:ת|ים|ות)?|תישמר|יישמר|לשמור|ישמור|שמירה)[^.!?;\n]{{0,25}}?(?:במכשיר|בדפדפן|בטלפון)",
)
_AR_N = r"(?:ال)?(?:تقدم|تقدّم|موسم|دوري|مراحل|مرحلة|مستويات|مستوى|إنجازات|انجازات|نتائج|ترتيب|بيانات|حالة\s+اللعبة)"
_AR_ASKS = (
    rf"(?<![\w])(?:حفظ|يحفظ|تحفظ|احفظ|يُحفظ|تُحفظ)\s+(?:\w+\s+){{0,2}}?{_AR_N}(?![\w])",                      # "يتم حفظ تقدم الموسم على الجهاز"
    rf"(?<![\w]){_AR_N}\s+(?:\w+\s+){{0,2}}?(?:محفوظ(?:ة|ين)?|يُحفظ|يحفظ|تُحفظ|تحفظ)(?![\w])",
    rf"(?<![\w])(?:يتذكر|تتذكر|تذكر)\s+(?:\w+\s+){{0,2}}?(?:مرحلة|المرحلة|التقدم|الموسم)(?![\w])",
    r"(?<![\w])حفظ[^.!?؟\n]{0,25}?(?:على|في)\s+(?:هذا\s+)?الجهاز",
)
_SAVE_ASKS = [re.compile(p, re.I) for p in (*_EN_ASKS, *_HE_ASKS, *_AR_ASKS)]
_AR_NEGATORS = frozenset("بدون بلا دون لا ليس عدم".split())


def _negated_save(clause: str) -> bool:
    """A negator directly before the keeper (the joystick check's own rule, plus the Arabic negators)."""
    if _negated_before(clause):
        return True
    words = _TOKEN.findall(clause)
    return bool(words) and words[-1] in _AR_NEGATORS


def wants_saved_progress(request: str) -> bool:
    """Does the brief ask the game to keep the player's progress on the device? A keeper in the game's or the player's context (see above), not negated. A QUESTION that the brief answers with a "no"
    in its next clause ("שומרים את הטבלה? לא צריך", "save the table? no need") is not an ask either."""
    clauses = re.split(r"(?<=[.!?;:\n\u2014])", request or '')
    for i, clause in enumerate(clauses):
        for pattern in _SAVE_ASKS:
            for hit in pattern.finditer(clause):
                head = clause[:hit.start()]
                if _negated_save(head[max((b.end() for b in _CLAUSE_BREAK.finditer(head)), default=0):]):
                    continue
                following = _TOKEN.findall(clauses[i + 1].lower())[:1] if i + 1 < len(clauses) else []
                if clause.rstrip().endswith('?') and following and (following[0] in _NEGATOR_WORDS or following[0] in _AR_NEGATORS):
                    continue
                return True
    return False


def unknown_art_roles(result: dict) -> list[dict]:
    """A change AFTER the build (edit.py) that makes the game draw a role through g.drawSprite that has no picture and that nobody decided (no kind): with generated art on nothing is drawn for it,
    so "add a dragon" would ship an invisible dragon. A finding that FAILS the step, naming the roles (a repair round gets the names; one still there in the last round is not ready). A normal build
    does not use this: there an undecided role is only a warning, as before."""
    out = []
    for where, m in (result.get('measures') or {}).items():
        roles = (m or {}).get('art_unknown_roles') or []
        if roles:
            out.append({'kind': 'art_role_missing', 'where': where, 'message': f'the change makes the game draw {", ".join(roles[:8])} with g.drawSprite and there is no picture for it: with generated art on nothing '
                        'is drawn, so the player cannot see it. A change cannot add a new picture: use a role that already has one (see existing_art.sprite_roles), or leave that part out'})
    return out


def missing_save(request: str, result: dict) -> list[dict]:
    """A WORD CHECK on the brief that FAILS the step: the customer asked the game to keep the player's progress on the device and the game never calls g.save
    (the code has no g.save call and none ran). A game that saves but only on an event the probe's bot never reaches is NOT judged: the code has the call."""
    m = ((result.get('measures') or {}).get('computer') or {}).get('save')
    if m is None or not wants_saved_progress(request):
        return []
    if m['static_save'] or m['calls']['saves']:
        return []
    return [{'kind': 'save_missing', 'where': 'computer', 'message': 'the brief asks the game to keep the player\'s progress on the device and the game never calls g.save: '
             "save the progress whenever it changes (g.save('season', {...})), load it in init (g.load('season', fallback)) and show it on the first screen"}]


RESULT_PREFIX = 'OMNI_FREE_GAME_PROBE '
_FUTURE = 'from __future__ import annotations\n'


_LINE_BREAKS = (('\x85', '\\u0085'), ('\u2028', '\\u2028'), ('\u2029', '\\u2029'))      # what str.splitlines() splits on that json.dumps(ensure_ascii=False) leaves as it is


def one_line(value) -> str:
    """The JSON of a result on ONE line for ever: a game's error text with U+2028, U+2029 or U+0085 in it was cut in two by the reader's splitlines() and the result
    was lost (2026-12-22, the independent reviewer). The three are written as their JSON escapes, so the text reads back the same."""
    text = json.dumps(value, ensure_ascii=False)
    for raw, escaped in _LINE_BREAKS:
        text = text.replace(raw, escaped)
    return text


def sandbox_main(play: bool, *, started: float | None = None, budget: float = PLAYTEST_BUDGET_SECONDS, probe=None, emit=None, exit_now=None) -> None:
    """What the sandbox runs (the game is the working directory). Without the pass: one measurement and ONE result line, as before. With it (2026-12-22): the
    measurement's result line is printed and flushed the moment the measurement is complete, then PLAYTEST_START, then the pass runs under its own clock (the budget
    is counted from `started`; the pass is not started when PLAYTEST_MIN_SECONDS are not left, and a watchdog gives it up and ends the process with exit 0 when the
    budget runs out), then the pictures, the pass's result on a line of its own, and the measurement's result line AGAIN last (the sandbox keeps the tail of stdout)."""
    import threading
    import time
    started = time.monotonic() if started is None else started
    exit_now = exit_now or os._exit
    lock = threading.Lock()
    gate = threading.Lock()                 # who finishes the run: the watchdog or the pass (only one of them does)
    state = {'over': False}

    def out(line: str) -> None:
        with lock:
            (emit or (lambda text: print(text, flush=True)))(line)
    if not play:
        out(RESULT_PREFIX + one_line(probe('.') if probe else probe_dir('.')))
        return
    timer: list = []

    def give_up() -> None:
        with gate:
            first, state['over'] = not state['over'], True
        if first:
            out(PLAYTEST_PREFIX + json.dumps({'status': 'NOT_RUN', 'reason': f'the pass did not finish within {budget:.0f} s of the start; it was given up', 'info': [], 'measures': {}}))
            exit_now(0)

    def measured(first: dict) -> str | None:
        out(RESULT_PREFIX + one_line(first))
        out(PLAYTEST_START)
        left = budget - (time.monotonic() - started)
        if left < PLAYTEST_MIN_SECONDS:
            return f'only {max(0.0, left):.0f} s were left after the measurement (the pass needs {PLAYTEST_MIN_SECONDS})'
        timer.append(threading.Timer(left, give_up))
        timer[0].daemon = True
        timer[0].start()
        return None
    result = (probe or probe_dir)('.', play=True, on_measured=measured)
    if timer:
        timer[0].cancel()
    with gate:
        first, state['over'] = not state['over'], True
    if not first:
        return
    pt = (result.get('measures') or {}).pop('playtest', None)
    shots = (pt.pop('shots', None) if isinstance(pt, dict) else None) or {}
    for name, b64 in shots.items():          # one picture a line, BEFORE the lines that must come through whole
        out(SHOT_PREFIX + json.dumps({'name': name, 'b64': b64}))
    out(PLAYTEST_PREFIX + one_line(pt if isinstance(pt, dict) else {'status': 'NOT_RUN', 'reason': 'the pass returned nothing', 'info': [], 'measures': {}}))
    out(RESULT_PREFIX + one_line(result))


_MAIN = '''

if __name__ == '__main__':      # staged into the sandbox: the game is the working directory
    import sys as _sys
    _budget = [a[7:] for a in _sys.argv[1:] if a.startswith('budget=')]
    sandbox_main('playtest' in _sys.argv[1:], **({'budget': float(_budget[0])} if _budget else {}))
'''


def sandbox_script() -> str:
    """This file's own source plus a main, for omni_prod.sandbox_script.staged_script (the sandbox runs the code the tests run)."""
    src = Path(__file__).read_text(encoding='utf-8')
    if _FUTURE not in src:
        raise RuntimeError('free_probe: the source no longer starts with its __future__ import; sandbox_script must follow')
    return src.replace(_FUTURE, '', 1) + _MAIN


def parse_shots(stdout: str) -> dict[str, bytes]:
    """{name: JPEG bytes} of the playtest's pictures in a sandbox's stdout. Only the names PLAYTEST_SHOTS, only a real JPEG, at most PLAYTEST_SHOT_CHARS each:
    a line that is cut, not JSON, not base64 or not a JPEG is left out (the sandbox keeps the tail of stdout, so a cut line is expected, never an error)."""
    import base64
    import binascii
    import json
    out: dict[str, bytes] = {}
    for line in (stdout or '').splitlines():
        if not line.startswith(SHOT_PREFIX):
            continue
        try:
            row = json.loads(line[len(SHOT_PREFIX):])
            name, text = row['name'], row['b64']
            data = base64.b64decode(text, validate=True) if isinstance(text, str) and len(text) <= PLAYTEST_SHOT_CHARS else b''
        except (ValueError, KeyError, TypeError, binascii.Error):
            continue
        if name in PLAYTEST_SHOTS and data[:3] == b'\xff\xd8\xff' and name not in out:
            out[name] = data
    return out


def parse_result(stdout: str) -> dict | None:
    import json
    for line in reversed((stdout or '').splitlines()):
        if line.startswith(RESULT_PREFIX):
            try:
                out = json.loads(line[len(RESULT_PREFIX):])
            except ValueError:
                continue                # a cut or partial line is not a result: the complete copy printed earlier (with the pass on) is
            return out if (isinstance(out, dict) and isinstance(out.get('ok'), bool) and isinstance(out.get('findings'), list)
                           and isinstance(out.get('measures'), dict)) else None
    return None


def playtest_started(stdout: str) -> bool:
    """The measurement was complete (and printed) before the pass began: only then may a process that did not end well still hand over its result."""
    return PLAYTEST_START in (stdout or '').splitlines()


def parse_playtest(stdout: str) -> dict | None:
    """The pass's own result line, or None when there is none. A line that is cut, not JSON or of another shape is NOT_RUN with the reason, never an exception."""
    for line in reversed((stdout or '').splitlines()):
        if not line.startswith(PLAYTEST_PREFIX):
            continue
        try:
            row = json.loads(line[len(PLAYTEST_PREFIX):])
        except ValueError:
            continue
        if (isinstance(row, dict) and row.get('status') in ('done', 'NOT_RUN') and isinstance(row.get('info'), list) and isinstance(row.get('measures'), dict)
                and all(isinstance(i, dict) for i in row['info'])):
            return row
        return {'status': 'NOT_RUN', 'reason': 'the pass returned a result of a shape that is not understood', 'info': [], 'measures': {}}
    return None
