"""game_probe: a built game is played in a real Chromium before anyone calls it ready (warehouse 134, acceptance 2-4).

It opens the page twice, at a computer's width with a keyboard and at a phone's width with a touch screen (a rider game,
G4a, a third time: a 1024x600 tablet with a touch screen), and reports what a player would meet:

  page_error         an uncaught exception or a console error
  blank_canvas       the canvas shows one flat colour: nothing is drawn
  input_ignored      a key (computer) or the on-screen button (phone) does not change the game
  no_touch_controls  on a touch screen there is no button to play with, or it is smaller than 44 px
  score_never_rose   a simple player (holds forward, jumps at walls, shoots at the nearest enemy, makes the
                     suggested swap) never scores
  never_ends         stepping past the time limit reaches no end
  no_end_screen      the game ended but the end screen with its words is not shown
  slow               fewer than 30 frames in one second
  not_proven_winnable  a solver searching inputs on the game's own simulation found no win of a level in its budget
                     (warehouse 151); the finding names the level and the furthest point reached
  idle_win           a player who presses nothing wins a level
  loss_unreachable   no input sequence loses the game

The simple player reads window.__game, the runtime's window into its own state, and plays with real keyboard, mouse
and touch events; fastForward steps the same 60 Hz simulation the frame loop steps. The solver plays through the
runtime's save/restore/play/pick seam, which calls the same press(), match.pick() and step() the keys and taps reach.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# The probe is shipped to the browser sandbox as ONE file (see sandbox_script below), so it imports nothing from the package: this table is a copy of
# omni_prod/game_serve.IMAGE_TYPES, and tests/test_game_serve.py keeps the two equal.
IMAGE_TYPES = {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}

DESKTOP = {'width': 1280, 'height': 800}
PHONE = {'width': 390, 'height': 844}
TABLET = {'width': 1024, 'height': 600}
TABLET_KINDS = ('rider',)          # the kinds also played on a tablet (G4a); the others keep their two widths for now
MIN_FPS = 30
MIN_TARGET_PX = 44

# Sampled inside the game's own area: the letterbox bars around it are one flat colour by design.
_NOT_BLANK = """() => { const c = document.getElementById('game'); const x = c.getContext('2d');
  const r = c.width / c.height, a = r > 16 / 9 ? [c.height * 16 / 9, c.height] : [c.width, c.width * 9 / 16];
  const area = (c.height > c.width && window.__game.kind === 'match') ? [Math.min(c.width, c.height * 9 / 16), Math.min(c.height, c.width * 16 / 9)] : a;
  const ox = (c.width - area[0]) / 2, oy = (c.height - area[1]) / 2;
  const seen = new Set(); for (let i = 1; i < 16; i++) for (let j = 1; j < 9; j++) {
    const d = x.getImageData(Math.floor(ox + area[0] * i / 16), Math.floor(oy + area[1] * j / 9), 1, 1).data;
    seen.add((d[0] >> 4) + ',' + (d[1] >> 4) + ',' + (d[2] >> 4)); } return seen.size; }"""
_SCREEN = """() => { const s = document.getElementById('screen'); const r = s.getBoundingClientRect();
  return { shown: !s.hidden && getComputedStyle(s).display !== 'none' && r.width > 0, text: s.innerText }; }"""
_BUTTONS = """() => [...document.querySelectorAll('#touch .tb')].map(b => { const r = b.getBoundingClientRect();
  const s = getComputedStyle(b); return { cls: b.className, w: r.width, h: r.height, x: r.x + r.width / 2, y: r.y + r.height / 2,
  visible: s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && !b.closest('[hidden]'),
  inside: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight }; })"""


# ---- proof of play (warehouse 151): a win found by search, a loss reachable, no win for a player who does nothing ----
# The simple player above only shows that the controls score; it does not show the game can be won (2026-12-04: it fell
# into the sample platformer's first pit three times and the probe still passed; a match build ended `lost` on both widths
# and passed). The solver searches inputs on the game's own simulation through window.__game.save/restore/play/pick, the
# real step() with the real input path, never a copy of the rules. A beam search per level: every SEG steps each kept state
# tries each input, states are merged by a coarse key, and the best BEAM by the kind's progress go on. Its budget is
# simulation steps (and a wall-clock cap); a budget spent without a win is "not proven", a failure that names the level
# and the furthest point reached.
SOLVER_BUDGET_STEPS = 400_000     # 60 per second of play; the sample platformer's win costs about a fifth of it
PLATFORMER_REF_COLS, RUNNER_REF_SECONDS, SHOOTER_REF_ENEMIES, RIDER_REF_TILES = 60, 45, 30, 161     # the samples' sizes
SOLVER_WALL_MS = 45_000           # inside one 150 s sandbox attempt (builder.BROWSER_PROBE_SECONDS) with both widths
_SOLVER = r"""(a) => {
  const g = window.__game, t0 = performance.now(), kind = g.kind;
  g.begin();                                    // the game as a player's start makes it: the frame loop has not moved it on
  const start = g.save();
  let spent = 0, limit = 0;                     // `limit` is `spent` plus what the search in hand may use (its level's budget)
  const S = () => g.state();
  const wallOut = () => performance.now() - t0 > a.wallMs;
  const over = () => spent >= limit || wallOut();
  const run = (keys, n) => { const s0 = S().steps, st = g.play(keys, n); spent += S().steps - s0; return st; };
  const plan = {
    platformer: { seg: 6, beam: 48, acts: [['right'], ['right', 'jump'], ['jump'], ['left'], ['left', 'jump'], []],
      value: s => s.lives * 1e5 + s.player.x,
      key: s => [s.lives, Math.round(s.player.x / 6), Math.round(s.player.y / 6), s.score].join(),
      far: s => ({ x: s.player.x, of_x: a.width }) },
    runner: { seg: 6, beam: 12, acts: [[], ['jump']],
      value: s => s.lives * 1e5 + s.time,
      key: s => [s.lives, Math.round(s.player.y / 4), s.score].join(),
      far: s => ({ time_s: Math.round(s.time * 10) / 10, of_s: a.length }) },
    shooter: { seg: 9, beam: 24, acts: [['jump', 'left'], ['jump', 'right'], ['jump'], ['jump', 'up'], ['jump', 'down']],
      value: (s, seen) => s.lives * 1e5 + s.level * 1e4 + s.score * 10 - Math.abs(seen.targetDx || 0) / 10,
      key: s => [s.lives, s.level, Math.round(s.player.x / 12), Math.round(s.player.y / 12), s.score].join(),
      far: s => ({ wave: s.level + 1, of_waves: a.waves, score: s.score }) },
    // the rider: gas always on (a rider who coasts only loses speed); jump, lean back, lean forward or nothing. The key keeps
    // speed and angle apart, so two riders at one place with different spin are not merged.
    rider: { seg: 6, beam: 24, acts: [['right'], ['right', 'jump'], ['right', 'left'], ['right', 'down'], []],
      value: s => s.lives * 1e5 + s.player.x,
      key: (s, se) => [s.lives, Math.round(s.player.x / 8), Math.round(s.player.y / 8), Math.round(se.vx / 40), Math.round(se.angle * 4),
                       se.airborne ? 1 : 0].join(),
      far: s => ({ x: s.player.x, of_x: Math.round(g.layer.finish()) }) },
    match: { beam: 6, value: s => s.score * 100 + s.moves,
      far: s => ({ score: s.score, of_score: a.target, moves_left: s.moves }) }
  }[kind];
  if (!plan) throw new Error('game_probe: the solver has no plan for kind ' + kind);
  const MOVE_STEPS = 30;                        // a match move takes half a second of play, so the time limit still counts
  const moves = [];
  if (kind === 'match') for (let r = 0; r < a.rows; r++) for (let c = 0; c < a.cols; c++) {
    if (c + 1 < a.cols) moves.push([{ c: c, r: r }, { c: c + 1, r: r }]);
    if (r + 1 < a.rows) moves.push([{ c: c, r: r }, { c: c, r: r + 1 }]); }
  function apply(i) {                           // one input of the plan from where the game is now; its status
    if (kind !== 'match') return run(plan.acts[i], plan.seg);
    const m0 = S().moves, st = g.pick(moves[i][0], moves[i][1]);
    if (st !== 'playing') return st;
    if (S().moves === m0) return 'refused';     // not a match: the board took the swap back, no move was spent
    return run([], MOVE_STEPS);
  }
  const inputs = kind === 'match' ? moves.length : plan.acts.length;
  // value(state) ranks the kept states; goal(status, state) ends the search
  function search(snap, goal, value) {
    g.restore(snap);
    const s0 = S(), from = spent;
    let layer = [{ snap: snap, v: value(s0, g.sense()), s: s0, path: [] }], best = layer[0];
    while (layer.length && !over()) {
      const next = new Map();
      for (const node of layer) {
        for (let i = 0; i < inputs && !over(); i++) {
          g.restore(node.snap);
          const st = apply(i), s = S(), path = node.path.concat([i]);
          if (goal(st, s)) return { found: true, snap: g.save(), steps: spent - from, best: s, path: path };
          if (st !== 'playing') continue;
          const sn = g.save(), se = g.sense(), v = value(s, se), k = plan.key ? plan.key(s, se) : sn, prev = next.get(k);
          if (!prev || prev.v < v) next.set(k, { snap: sn, v: v, s: s, path: path });
          if (v > best.v) best = { v: v, s: s };
        }
        if (over()) break;
      }
      layer = [...next.values()].sort((p, q) => q.v - p.v).slice(0, plan.beam);
    }
    return { found: false, steps: spent - from, best: best.s, exhausted: spent >= limit, wall: wallOut() };
  }
  const idleSteps = Math.round((a.timeLimit + 5) * 60);
  // a platformer's levels follow one another in one run; the other kinds have one level (a shooter's waves are its parts)
  const done = (st, s, n) => st === 'won' || (kind === 'platformer' && st === 'playing' && s.level > n);
  const levels = [], route = [];
  let snap = start;
  for (let n = (g.restore(start), S().level); n < a.levels; n++) {
    const lv = { level: n };
    g.restore(snap);                            // a player who presses nothing, from this level's start
    const idle = g.play([], idleSteps);
    lv.idle_end = idle; lv.idle_wins = done(idle, S(), n) || (kind === 'platformer' && S().level > n);
    lv.loss_reachable = idle === 'lost';
    if (!lv.loss_reachable) {                   // the game must be losable: search for a loss as hard as for a win
      limit = spent + a.lossBudget;
      lv.loss_reachable = search(snap, st => st === 'lost', s => -s.lives * 1e5 + s.time).found;
    }
    limit = spent + a.budgets[n];               // this level's own allowance, not what the levels before it left over
    const win = search(snap, (st, s) => done(st, s, n), plan.value);
    lv.won_by_solver = win.found; lv.steps = win.steps; lv.budget = a.budgets[n]; lv.furthest = plan.far(win.best);
    if (!win.found) { lv.budget_exhausted = !!win.exhausted; lv.wall_capped = !!win.wall; }
    levels.push(lv);
    if (!win.found) break;
    lv.inputs = win.path.length; route.push(...win.path);
    lv.won_at = { time_s: Math.round(win.best.time * 10) / 10, lives: win.best.lives };
    g.restore(win.snap);
    if (S().status === 'won') break;
    snap = win.snap;
  }
  // the route found, played again from the saved start (begin()) in one go: a save or restore that is not exact cannot pass this
  let replay = null;
  if (levels.length && levels[levels.length - 1].won_by_solver) {
    g.restore(start);
    let st = 'playing';
    for (const i of route) { st = apply(i); if (st !== 'playing' && st !== 'refused') break; }
    replay = st;
  }
  g.restore(start);
  return { levels: levels, of_levels: a.levels, steps: spent, budget_steps: a.budgets.reduce((x, y) => x + y, 0), wall_cap_ms: a.wallMs, replay: replay,
           wall_ms: Math.round(performance.now() - t0) };
}"""


def _level_weight(defn: dict, n: int) -> float:
    """How big level n is next to the sample's, which the base budget is sized for (never below 1). The search needs steps
    in proportion to the play it has to find: a platformer's width, a runner's seconds, a shooter's enemies, a rider's tiles."""
    kind = defn['kind']
    if kind == 'rider':
        return max(1.0, sum(p['len'] for p in defn['track']) / RIDER_REF_TILES)
    lv = defn['levels'][n]
    if kind == 'platformer':
        return max(1.0, len(lv['rows'][0]) / PLATFORMER_REF_COLS)
    if kind == 'runner':
        return max(1.0, lv['length_s'] / RUNNER_REF_SECONDS)
    if kind == 'shooter':
        return max(1.0, sum(w['count'] for w in lv['waves']) / SHOOTER_REF_ENEMIES)
    return 1.0


def _solve(page, defn: dict, budget: int, wall_ms: int) -> dict:
    """Run the solver. `budget` is the allowance of a sample-sized level, in simulation steps; each level gets that times its
    own weight (_level_weight), so a longer level is not starved by a shared pool. `wall_ms` is the cap on the whole search."""
    kind = defn['kind']
    lv0 = (defn.get('levels') or [{}])[0]          # a rider game has a track, not levels: it is one level
    width = len(lv0['rows'][0]) * 40 if kind == 'platformer' else None
    count = len(defn['levels']) if kind != 'rider' else 1
    return page.evaluate(_SOLVER, {
        'budgets': [int(budget * _level_weight(defn, n)) for n in range(count)], 'lossBudget': int(budget) // 4,
        'wallMs': int(wall_ms), 'timeLimit': defn['time_limit_s'],
        'levels': count, 'width': width, 'length': lv0.get('length_s'),
        'waves': len(lv0.get('waves') or ()), 'target': lv0.get('target'), 'cols': lv0.get('cols'), 'rows': lv0.get('rows')})


def _solver_findings(res: dict) -> list[tuple[str, str]]:
    """What the solver's report means for the build. Closed: a level not proven, a win by idling or a game that cannot be
    lost each fail it, and a report that covers fewer levels than the game has fails it too."""
    out = []
    for lv in res['levels']:
        n = lv['level'] + 1
        if lv['idle_wins']:
            out.append(('idle_win', f'level {n}: a player who presses nothing wins it ({lv["idle_end"]})'))
        if not lv['loss_reachable']:
            out.append(('loss_unreachable', f'level {n}: no input sequence loses the game'))
        if not lv['won_by_solver']:
            # a stop by the clock is not a spent budget: the two are told apart, and the numbers of both are in the message
            if lv.get('wall_capped'):
                why = f'the wall-clock cap of {res.get("wall_cap_ms", SOLVER_WALL_MS) / 1000:g} s stopped the search, not the step budget'
            elif lv.get('budget_exhausted'):
                why = 'the budget ran out'
            else:
                why = 'every path ended'
            out.append(('not_proven_winnable', f'level {n}: no win found in {lv["steps"]} simulation steps '
                                               f'({lv.get("budget", res["budget_steps"])} allowed for this level, {why}); furthest {lv["furthest"]}'))
    covered = [lv['level'] for lv in res['levels']]
    if not out and (not res['levels'] or covered != list(range(res['of_levels'])) or not res['levels'][-1]['won_by_solver']):
        # every level, from the first, in order: a report of level 2 alone (the first was won before the solver looked)
        # or a report that stops early proves nothing about the levels it does not name
        out.append(('not_proven_winnable', f'the solver covered levels {[n + 1 for n in covered]} of {res["of_levels"]}, '
                                           f'it must cover 1 to {res["of_levels"]}, each won'))
    if not out and res['replay'] != 'won':
        out.append(('not_proven_winnable', f'the winning route played again from the saved start ended {res["replay"]!r}, not won'))
    return out


def _chromium():
    from playwright.sync_api import sync_playwright
    return sync_playwright


def _launch(p):
    exe = os.environ.get('OMNI_CHROMIUM') or os.environ.get('CHROMIUM_PATH')
    kw = {'args': ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']}
    if exe:
        kw['executable_path'] = exe
    return p.chromium.launch(**kw)


def _state(page):
    return page.evaluate('() => window.__game.state()')


def _ff(page, seconds):
    return page.evaluate('(s) => window.__game.fastForward(s)', seconds)


def _moved(a, b):
    return (a['player'], a['cursor'], a['selected']) != (b['player'], b['cursor'], b['selected'])


def _play_for_score(page, kind, tap=None):
    """A deliberately simple player. It uses only what a person could see, through window.__game.sense()."""
    kb = page.keyboard
    if kind == 'match':
        for _ in range(3):
            pair = page.evaluate('() => window.__game.hint()')
            if not pair:
                return
            for cell in pair:
                pt = page.evaluate('(a) => window.__game.cellCenter(a.c, a.r)', cell)
                (tap or page.mouse.click)(pt['x'], pt['y'])
            if _state(page)['score'] > 0:
                return
        return
    if kind == 'platformer':
        kb.down('ArrowRight')
        for _ in range(160):
            s = page.evaluate('() => window.__game.sense()')
            if any(s.get(k) for k in ('wallAhead', 'gapAhead', 'enemyAhead', 'spikeAhead', 'coinAbove')):
                kb.press('Space')
            if _ff(page, 0.2) != 'playing' or _state(page)['score'] > 0:
                break
        kb.up('ArrowRight')
        return
    if kind == 'shooter':
        kb.down('Space')
        held = None
        for _ in range(200):
            dx = page.evaluate('() => window.__game.sense()').get('targetDx', 0)
            want = 'ArrowRight' if dx > 12 else 'ArrowLeft' if dx < -12 else None
            if want != held:
                if held:
                    kb.up(held)
                if want:
                    kb.down(want)
                held = want
            if _ff(page, 0.15) != 'playing' or _state(page)['score'] > 0:
                break
        if held:
            kb.up(held)
        kb.up('Space')
        return
    if kind == 'rider':
        # full gas; a jump at a gap's edge; in the air the lean the rider's own sense() asks for (keys a person would hold)
        kb.down('ArrowRight')
        held = None
        for _ in range(600):
            s = page.evaluate('() => window.__game.sense()')
            if s.get('jumpNow'):
                kb.press('Space')
            want = s.get('lean')
            key = {'back': 'ArrowLeft', 'fwd': 'ArrowDown'}.get(want)
            if key != held:
                if held:
                    kb.up(held)
                if key:
                    kb.down(key)
                held = key
            if _ff(page, 0.05) != 'playing' or _state(page)['score'] > 0:
                break
        if held:
            kb.up(held)
        kb.up('ArrowRight')
        return
    if kind == 'runner':
        for _ in range(300):
            if page.evaluate('() => window.__game.sense()').get('obstacleAhead'):
                kb.press('Space')
            if _ff(page, 0.1) != 'playing' or _state(page)['score'] > 0:
                break
        return
    raise ValueError(f'game_probe: unknown kind {kind!r}')


def _run(browser, url, *, phone: bool, defn: dict, solver_budget: int, where: str | None = None) -> tuple[list[dict], dict]:
    where = where or ('phone' if phone else 'computer')
    texts, time_limit = defn['texts'], defn['time_limit_s']
    findings: list[dict] = []

    def find(kind, message):
        findings.append({'kind': kind, 'where': where, 'message': message[:300]})

    opts = {'viewport': TABLET if where == 'tablet' else PHONE if phone else DESKTOP}
    if phone:
        opts.update(has_touch=True, is_mobile=True)
    ctx = browser.new_context(**opts)
    page = ctx.new_page()
    errors: list[str] = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    page.goto(url)
    page.wait_for_function('() => window.__game && window.__game.state().frames > 3', timeout=10000)
    kind = page.evaluate('() => window.__game.kind')
    tap = (lambda x, y: page.touchscreen.tap(x, y)) if phone else None
    m: dict = {}

    # start the way a person does
    if phone:
        box = page.locator('#screen-btn').bounding_box()
        page.touchscreen.tap(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    else:
        page.keyboard.press('Enter')
    page.wait_for_timeout(150)
    if _state(page)['status'] != 'playing':
        find('input_ignored', 'the start button or Enter did not start the game')
        ctx.close()
        return findings, m

    if not phone:                       # the rules are the same at both widths: the proof of play runs once, at the start
        m['solver'] = _solve(page, defn, solver_budget, SOLVER_WALL_MS)
        for k, message in _solver_findings(m['solver']):
            find(k, message)

    m['colours'] = page.evaluate(_NOT_BLANK)
    if m['colours'] < 4:
        find('blank_canvas', f'only {m["colours"]} colour(s) on the canvas')

    f0 = _state(page)['frames']
    page.wait_for_timeout(1000)
    m['fps'] = _state(page)['frames'] - f0
    if m['fps'] < MIN_FPS:
        find('slow', f'{m["fps"]} frames in one second (at least {MIN_FPS})')

    before = _state(page)
    if phone and kind == 'match':
        a, b = (page.evaluate(f'() => window.__game.cellCenter({c}, 1)') for c in (1, 2))
        m['cell_px'] = round(abs(b['x'] - a['x']), 1)
        if m['cell_px'] < MIN_TARGET_PX:
            find('no_touch_controls', f'a board cell is {m["cell_px"]} px wide on the phone (at least {MIN_TARGET_PX})')
        pt = a
        page.touchscreen.tap(pt['x'], pt['y'])
        _ff(page, 0.05)
    elif phone:
        buttons = page.evaluate(_BUTTONS)
        m['buttons'] = len(buttons)
        usable = [b for b in buttons if b['visible'] and b['inside'] and b['w'] >= MIN_TARGET_PX and b['h'] >= MIN_TARGET_PX]
        if not usable or len(usable) != len(buttons):
            find('no_touch_controls', f'{len(usable)} usable of {len(buttons)} on-screen buttons (need all, at least one, '
                                      f'{MIN_TARGET_PX} px or larger, inside the screen)')
        if usable:
            b = next((b for b in usable if 'tb-right' in b['cls']), usable[0])
            page.touchscreen.tap(b['x'], b['y'])
            _ff(page, 0.3)
    else:
        page.keyboard.down('ArrowRight')
        _ff(page, 0.3)
        page.keyboard.up('ArrowRight')
        if kind == 'runner':
            page.keyboard.press('Space')
            _ff(page, 0.1)
    after = _state(page)
    if not _moved(before, after):
        find('input_ignored', f'{"a tap" if phone else "a key"} did not change the game')
    page.wait_for_timeout(150)          # an on-screen tap is held for 120 ms; let it go before the player starts

    if _state(page)['status'] == 'playing':
        _play_for_score(page, kind, tap)
    m['score'] = _state(page)['score']
    if m['score'] <= 0:
        find('score_never_rose', 'a simple player never scored')

    status = _ff(page, time_limit + 5)
    m['end'] = status
    if status not in ('won', 'lost'):
        find('never_ends', f'still {status!r} after the time limit')
    else:
        scr = page.evaluate(_SCREEN)
        words = texts['win'] if status == 'won' else texts['lose']
        if not scr['shown'] or words not in scr['text']:
            find('no_end_screen', f'the game ended ({status}) but the end screen with {words!r} is not shown')
    for e in errors:
        find('page_error', e)
    ctx.close()
    return findings, m


def serve_game(directory: str):
    """The game's folder over HTTP on a free local port, as a deployment serves it. Returns (server, address of index.html).
    The browser asks for /favicon.ico by itself; the game has none, and the 404 would be a console error that is not the
    game's: it is answered 204. The caller shuts the server down."""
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


def probe_dir(directory: str, defn: dict, *, launch=None, serve: bool = False,
              solver_budget: int = SOLVER_BUDGET_STEPS) -> dict:
    """Play the game that sits in `directory` (index.html and its files) at both widths. Returns {'ok', 'findings',
    'measures'}; ok only with zero findings. A page with art (`serve`) is served over HTTP, as a deployment serves it: from
    a file:// address its images are cross-origin and taint the canvas the probe reads. A page with none opens from the
    file, as it always did. This function and everything it calls import nothing of omni_prod: sandbox_script() stages
    this file's source into the browser sandbox and runs it there."""
    server, url = None, (Path(directory) / 'index.html').resolve().as_uri()
    if serve:
        server, url = serve_game(directory)
    try:
        with _chromium()() as p:
            browser = (launch or _launch)(p)
            try:
                findings, measures = [], {}
                passes = [('computer', False), ('phone', True)]
                if defn.get('kind') in TABLET_KINDS:
                    passes.append(('tablet', True))
                for where, touch in passes:
                    f, m = _run(browser, url, phone=touch, defn=defn, solver_budget=solver_budget, where=where)
                    findings += f
                    measures[where] = m
            finally:
                browser.close()
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
    return {'ok': not findings, 'findings': findings, 'measures': measures}


def probe_html(html: str, defn: dict, *, launch=None, files: dict | None = None,
               solver_budget: int = SOLVER_BUDGET_STEPS) -> dict:
    """Play the page at both widths. `files` are the other files of the game ({'assets/148ai-player.png': bytes}), written
    next to the page so its art loads as it will."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'index.html').write_text(html, encoding='utf-8')
        for name, data in (files or {}).items():
            target = (Path(d) / name).resolve()
            if Path(d).resolve() not in target.parents:
                raise ValueError(f'game_probe: {name!r} is outside the game')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return probe_dir(d, defn, launch=launch, serve=bool(files), solver_budget=solver_budget)


# ---- the same probe inside the browser sandbox (the road the site's BrowserFlowExecutor takes) -------------------------
RESULT_PREFIX = 'OMNI_GAME_PROBE '
_FUTURE = 'from __future__ import annotations\n'
_MAIN = '''

if __name__ == '__main__':      # staged into the sandbox: the game is the working directory (the snapshot's files)
    import json as _json
    _defn = _json.load(open('game.json', encoding='utf-8'))
    _res = probe_dir('.', _defn, serve=bool(_defn.get('art')))
    print(%r + _json.dumps(_res, ensure_ascii=False))
''' % RESULT_PREFIX


def sandbox_script() -> str:
    """This file's own source plus a main, as one script for omni_prod.sandbox_script.staged_script. Not a copy of the probe:
    the sandbox runs the very code the tests run. The `from __future__` line is dropped because the stager puts its prelude
    before the source; the image's Python (3.12) needs it for nothing here."""
    src = Path(__file__).read_text(encoding='utf-8')
    if _FUTURE not in src:
        raise RuntimeError('game_probe: the source no longer starts with its __future__ import; sandbox_script must follow')
    return src.replace(_FUTURE, '', 1) + _MAIN


def parse_result(stdout: str) -> dict | None:
    """The probe's result line from what the sandbox printed, or None when there is none or it is not a result."""
    import json
    for line in reversed((stdout or '').splitlines()):
        if line.startswith(RESULT_PREFIX):
            try:
                out = json.loads(line[len(RESULT_PREFIX):])
            except ValueError:
                return None
            return out if (isinstance(out, dict) and isinstance(out.get('ok'), bool) and isinstance(out.get('findings'), list)
                           and isinstance(out.get('measures'), dict)) else None
    return None
