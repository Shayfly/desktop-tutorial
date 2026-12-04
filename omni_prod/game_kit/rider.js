/* 148AI game layer `rider` (game plan G4a): an original 2D trick-riding game -- a rider on a two-wheeled vehicle crosses a
 * hilly track, jumps gaps, flips in the air and collects gems that the engine places along the real jump arcs.
 *
 * Two parts in one file:
 *   RiderCore  -- the simulation. One rigid body (x, y, angle) on two spring-damper wheels against a ground built from a
 *                 closed list of pieces (flat, hill, slope, ramp, bumps, gap). A fixed 60 Hz step of SUB sub-steps, no
 *                 Math.random, no clock: the same definition and the same inputs give the same states, in node and in a page
 *                 (tests/test_game_rider.py compares the trace hash of the frame loop, of fastForward and of node).
 *                 It emits events {type, step, data} into a queue (S.events); effects, sound and the HUD only read it.
 *   the page layer -- registers window.__148aiKinds.rider: the runtime (runtime.js) hands it its host (canvas, input, end
 *                 screen) and plays it like its own kinds. Effects use their OWN random source; the game's never moves.
 * The model never writes any of this: it writes a definition that omni_prod/game_kit/rider.py validates (148ai.game/3).
 */
(function (root) {
  'use strict';
  var STEP = 1 / 60, SUB = 4, GRAV = 1100, TILE = 40, DX = 10, BASE = 400, PIT = 1000;
  var PIECES = { flat: 1, hill: 1, slope: 1, ramp: 1, bumps: 1, gap: 1 };
  var MAX_COMBO = 5;
  // Everything step() reads or writes that decides how the game goes on. save() copies exactly these (and the items taken, and
  // which pieces already paid a trick); restore() puts them back. The solver (probe.py) searches by save/restore, so a field
  // missing here is a search that plays a game the real one is not: tests/test_game_rider.py replays a run from a saved step.
  var STATE_FIELDS = ['x', 'y', 'a', 'vx', 'vy', 'w', 'wheelRot', 'air', 'rot', 'status', 'score', 'combo', 'steps', 'crashes',
                      'lives', 'checkpoint', 'jumpCool', 'jumped', 'inv', 'hash', 'botFlip', 'takeoffX'];

  // ---- the ground: a closed vocabulary of pieces -> a height field sampled every DX px (y grows downward) ----
  function buildTrack(track) {
    var ys = [], rims = [], pits = [], marks = [], y = BASE;
    function push(v, pit, rim) { ys.push(v); pits.push(!!pit); rims.push(pit ? rim : v); }
    track.forEach(function (p, idx) {
      if (!PIECES[p.piece]) throw new Error('rider: unknown ground piece ' + p.piece);
      var n = Math.round(p.len * TILE / DX), i, t, h = (p.h || 0) * TILE, y0 = y;
      marks.push({ piece: p.piece, x0: ys.length * DX, x1: (ys.length + n) * DX, idx: idx, len: p.len });
      if (p.piece === 'flat') for (i = 0; i < n; i++) push(y);
      else if (p.piece === 'hill') for (i = 0; i < n; i++) { t = i / n; push(y0 - h * Math.sin(Math.PI * t)); }
      else if (p.piece === 'slope') { for (i = 0; i < n; i++) { t = i / n; push(y0 - h * (0.5 - 0.5 * Math.cos(Math.PI * t))); } y = y0 - h; }
      else if (p.piece === 'ramp') for (i = 0; i < n; i++) { t = i / n; push(y0 - h * t * t); }       // a lip, then back down
      else if (p.piece === 'bumps') for (i = 0; i < n; i++) { t = i / n; push(y0 - 14 * Math.abs(Math.sin(Math.PI * t * p.len / 2))); }
      else for (i = 0; i < n; i++) push(y0 + PIT, true, y0);                                           // gap: a pit
    });
    push(y);
    var last = ys.length - 1;
    function idx(px) { var f = Math.max(0, Math.min(last - 0.001, px / DX)); return f; }
    return { ys: ys, pits: pits, dx: DX, len: last * DX, marks: marks, finish: last * DX - 60,
      at: function (px) { var f = idx(px), i = Math.floor(f); return ys[i] + (ys[i + 1] - ys[i]) * (f - i); },
      pieceAt: function (px) { for (var k = marks.length - 1; k >= 0; k--) if (px >= marks[k].x0) return marks[k].idx; return 0; },
      rim: function (px) { var i = Math.floor(idx(px)); return Math.min(rims[i], rims[i + 1]); },
      pit: function (px) { var i = Math.floor(idx(px)); return pits[i] || pits[i + 1]; },
      slope: function (px) { var i = Math.max(0, Math.min(last - 1, Math.floor(px / DX))); return Math.atan2(ys[i + 1] - ys[i], DX); } };
  }

  // the probe's and the tests' pilot reads only the state a player sees: where the ground goes, how high, how it is turned
  function wrap(v) { return ((v + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI; }

  function create(def, opts) {
    opts = opts || {};
    var T = buildTrack(def.track), v = def.player;
    var P = { power: 500 + v.power * 90, top: 300 + v.power * 45, air: 14 + v.air_control * 2.5, inertia: 800, k: 190, c: 16,
              r: 15, half: 26, drop: 14, head: 46, grip: 0.6 + v.grip * 0.05, hop: 430 };
    var S = { x: 80, y: 0, a: 0, vx: 0, vy: 0, w: 0, wheelRot: 0, air: 0, rot: 0, status: 'playing', score: 0, combo: 0, steps: 0,
              items: [], events: [], crashes: 0, lives: v.lives, ground: [false, false], checkpoint: 80, jumpCool: 0, jumped: false,
              inv: 0, hash: 2166136261, flight: null, flights: [], paid: [], takeoffX: 0, botFlip: false };
    S.y = T.at(S.x) - P.drop - P.r;
    var tricks = {}; def.tricks.forEach(function (t) { tricks[t.id] = t; });
    function emit(type, data) { S.events.push({ type: type, step: S.steps, data: data || {} }); }
    function wheel(side) { var ox = side * P.half, oy = P.drop, c = Math.cos(S.a), s = Math.sin(S.a); return { rx: ox * c - oy * s, ry: ox * s + oy * c }; }
    function respawn() {
      S.x = S.checkpoint; S.a = T.slope(S.x); S.y = T.at(S.x) - P.drop - P.r - 2;
      S.vx = S.vy = S.w = 0; S.air = 0; S.rot = 0; S.combo = 0; S.inv = 1; S.flight = null; S.botFlip = false;
    }
    function crash(why) {
      S.lives -= 1; S.crashes += 1;
      emit('crash', { why: why, x: S.x, y: S.y, lives: S.lives });
      if (S.lives <= 0) { S.status = 'lost'; emit('lost', {}); return; }
      respawn(); emit('respawn', { x: S.x });
    }
    function sub(dt, input) {
      var fx = 0, fy = GRAV, tq = 0, contacts = 0, i;
      for (i = 0; i < 2; i++) {
        var o = wheel(i ? 1 : -1), wx = S.x + o.rx, wy = S.y + o.ry, gy = T.at(wx), pen = wy + P.r - gy;
        S.ground[i] = pen > 0;
        if (pen <= 0) continue;
        if (pen > 2 * P.r) { crash('wall'); return; }                    // a wheel driven into the far side of a gap
        contacts += 1;
        var sl = T.slope(wx), nx = Math.sin(sl), ny = -Math.cos(sl), tx = Math.cos(sl), ty = Math.sin(sl);
        var pvx = S.vx - S.w * o.ry, pvy = S.vy + S.w * o.rx, vn = pvx * nx + pvy * ny, vt = pvx * tx + pvy * ty;
        var fn = Math.max(0, P.k * pen - P.c * vn), ft = -P.grip * vt * 0.9;   // the wheel's spring and damper; rolling grip
        var drive = (i === 0 && input.gas && vt < P.top) ? P.power : 0;          // the rear wheel drives
        ft += drive;
        if (input.brake) ft -= vt * 4;
        var Fx = fn * nx + ft * tx, Fy = fn * ny + ft * ty;
        fx += Fx; fy += Fy; tq += o.rx * Fy - o.ry * Fx + 0.75 * o.ry * drive * tx;   // arcade: a quarter of the drive turns the body
      }
      if (S.jumped === false && input.jump && contacts && S.jumpCool <= 0) {
        fy -= P.hop / dt; S.jumpCool = 0.5; S.jumped = true; emit('jump', { x: S.x });
      }
      if (S.jumpCool > 0) S.jumpCool -= dt;
      var lean = (input.back ? -1 : 0) + (input.fwd ? 1 : 0);
      S.vx += fx * dt; S.vy += fy * dt; S.w += tq * dt / P.inertia + lean * (contacts ? 3 : P.air) * dt;
      S.w *= contacts ? 0.985 : 0.998; if (S.w > 10) S.w = 10; if (S.w < -10) S.w = -10;
      S.x += S.vx * dt; S.y += S.vy * dt; S.a += S.w * dt;
      if (S.x < 20) { S.x = 20; S.vx = 0; }
      if (!contacts) {
        if (S.air === 0) S.takeoffX = S.x - S.vx * dt;
        S.air += dt; S.rot += S.w * dt;
        if (S.flight) S.flight.push([S.x, S.y]);
        else S.flight = [[S.x, S.y]];
      } else {
        if (S.air > 0.25) land();
        S.air = 0; S.rot = 0; S.flight = null;
      }
      if (S.y - T.rim(S.x) > 90) { crash('fell'); return; }              // fell into a gap
      var hx = S.x + P.head * Math.sin(S.a), hy = S.y - P.head * Math.cos(S.a);
      if (!T.pit(hx) && hy > T.at(hx) - 2) { crash('head'); return; }   // the rider's head touched the ground
      for (i = 0; i < S.items.length; i++) {
        var it = S.items[i];
        if (!it.got && Math.abs(it.x - S.x) < 34 && Math.abs(it.y - (S.y - 10)) < 44) {
          it.got = true; S.score += def.items.points; emit('item', { x: it.x, y: it.y, points: def.items.points });
        }
      }
      for (i = 0; i < T.marks.length; i++) {
        var m = T.marks[i];
        if (m.piece === 'flat' && m.len >= 4 && m.x0 + 40 > S.checkpoint && S.x > m.x0 + 40 && contacts === 2) {
          S.checkpoint = m.x0 + 40; emit('checkpoint', { x: S.checkpoint });
        }
      }
      if (S.x >= T.finish) { S.status = 'won'; emit('finish', { x: S.x }); }
    }
    function land() {
      var flips = Math.floor(Math.abs(S.rot) / (2 * Math.PI) + 0.2), id = S.rot < 0 ? 'backflip' : 'frontflip', pts;
      if (S.flight && S.air > 0.25) { S.flights.push(S.flight); }
      // A flight pays at most once per ground piece it took off from (hop farming: on 200 flat tiles a rider who only hops
      // scored 12 "air time" tricks; pressing jump over and over must not be a way to score). A repeat scores nothing and
      // breaks the combo; the landing still happens.
      var piece = T.pieceAt(S.takeoffX), repeat = S.paid.indexOf(piece) >= 0;
      if (repeat) S.combo = 0;
      else if (flips > 0 && tricks[id]) {
        S.paid.push(piece);
        S.combo = Math.min(MAX_COMBO, S.combo + 1); pts = tricks[id].points * flips * S.combo; S.score += pts;
        emit('trick', { id: id, label: tricks[id].label, count: flips, combo: S.combo, points: pts, x: S.x, y: S.y });
      } else if (S.air > 0.7 && tricks.air_time) {
        S.paid.push(piece);
        pts = tricks.air_time.points; S.score += pts; S.combo = 0;
        emit('trick', { id: 'air_time', label: tricks.air_time.label, count: 1, combo: 0, points: pts, x: S.x, y: S.y });
      } else S.combo = 0;
      emit('land', { air: Math.round(S.air * 100) / 100, repeat: repeat });
    }
    function mix(v) { var n = Math.round(v * 1000) | 0; S.hash = Math.imul(S.hash ^ (n & 0xffff), 16777619) >>> 0;
      S.hash = Math.imul(S.hash ^ (n >>> 16 & 0xffff), 16777619) >>> 0; }
    function step(input) {
      if (S.status !== 'playing') return;
      S.steps += 1; S.jumped = false;
      for (var i = 0; i < SUB && S.status === 'playing'; i++) sub(STEP / SUB, input);
      S.wheelRot += S.vx * STEP / P.r; if (S.inv > 0) S.inv -= STEP;
      mix(S.x); mix(S.y); mix(S.a); mix(S.score);
    }
    function sense() {
      var gy = T.pit(S.x) ? T.rim(S.x) : T.at(S.x), h = gy - (S.y + P.drop + P.r), ahead = S.x + P.half, next = null;
      for (var i = 0; i < T.marks.length; i++) if (T.marks[i].piece === 'gap' && T.marks[i].x0 >= ahead - 4) { next = T.marks[i]; break; }
      var airborne = !S.ground[0] && !S.ground[1], slopeAhead = T.slope(S.x + Math.max(60, S.vx * 0.35));
      var level = wrap(slopeAhead - S.a) * 7 - S.w * 1.1;               // in the air: which way to lean to land level
      return { airborne: airborne, height: h, angle: S.a, slopeAhead: slopeAhead, vy: S.vy, vx: S.vx, w: S.w,
               rot: S.rot, gapIn: next ? next.x0 - ahead : null,
               lean: !airborne ? null : level > 0.3 ? 'fwd' : level < -0.3 ? 'back' : null,
               jumpNow: !airborne && !!next && next.x0 - ahead < Math.max(18, S.vx * 0.09) };
    }
    // the whole state of the game as a plain object (the solver's seam, see STATE_FIELDS), and back
    function save() {
      var o = {}; STATE_FIELDS.forEach(function (f) { o[f] = S[f]; });
      o.ground = S.ground.slice(); o.paid = S.paid.slice(); o.got = S.items.map(function (it) { return it.got ? 1 : 0; });
      return o;
    }
    function restore(o) {
      STATE_FIELDS.forEach(function (f) { if (!(f in o)) throw new Error('rider: a saved state without ' + f); S[f] = o[f]; });
      S.ground = o.ground.slice(); S.paid = o.paid.slice(); S.items.forEach(function (it, k) { it.got = !!o.got[k]; });
      S.flight = null; S.events = [];          // the flight trace only places collectibles; the events were already read
    }
    var game = { S: S, T: T, P: P, step: step, sense: sense, save: save, restore: restore };
    S.items = opts.items ? opts.items.map(function (it) { return { x: it.x, y: it.y, got: false }; }) : placeItems(def);
    return game;
  }

  // ---- collectibles: the ENGINE places them on the arcs a pilot really flies (never the model, never in pixels) ----
  function placeItems(def) {
    var g = create(def, { items: [] }), n = 0, limit = def.time_limit_s * 60;
    while (g.S.status === 'playing' && n < limit) { g.step(bot(g, 'steady')); n += 1; }
    var out = [], per = def.items.per_jump;
    g.S.flights.slice(0, 12).forEach(function (f) {
      if (f.length < 12) return;
      for (var k = 1; k <= per; k++) { var p = f[Math.floor(k * (f.length - 1) / (per + 1))]; out.push({ x: Math.round(p[0]), y: Math.round(p[1] - 10) }); }
    });
    return out.map(function (it) { return { x: it.x, y: it.y, got: false }; });
  }

  // ---- the pilot: full gas; jumps a gap at its edge; in the air it flips when there is time, otherwise levels to the ground
  function bot(game, style) {
    var s = game.sense(), S = game.S, P = game.P, input = { gas: true, back: false, fwd: false, brake: false, jump: false };
    if (!s.airborne) {
      S.botFlip = false;
      if (s.jumpNow) input.jump = true;
      else if (style === 'tricks' && game.T.at(S.x + 45) - game.T.at(S.x + 5) > 40) input.jump = true;   // the lip of a ramp
      return input;
    }
    var hgt = Math.max(0, s.height), tLeft = (-s.vy + Math.sqrt(Math.max(0, s.vy * s.vy + 2 * GRAV * hgt))) / GRAV;
    if (style === 'tricks' && !S.botFlip && tLeft > 0.8 && Math.abs(S.rot) < 0.5) S.botFlip = true;
    if (S.botFlip) {
      var need = 2 * Math.PI - Math.abs(S.rot), stop = s.w * s.w / (2 * P.air);
      if (need > stop + 0.25) { input.back = true; return input; }
      S.botFlip = false;
    }
    if (s.lean === 'fwd') input.fwd = true; else if (s.lean === 'back') input.back = true;
    return input;
  }

  // ---- numbers inside right-to-left text: "+300" stays "+300" (a left-to-right isolate), never "300+" ----
  function pointsText(n) { return '\u2066+' + n + '\u2069'; }

  // the inputs of one step <-> one character, so a run can be replayed exactly ("tape"): gas 1, back 2, fwd 4, jump 8
  var TAPE = '0123456789abcdef';
  function encode(inp) { return TAPE[(inp.gas ? 1 : 0) | (inp.back ? 2 : 0) | (inp.fwd ? 4 : 0) | (inp.jump ? 8 : 0)]; }
  function decode(ch) { var b = TAPE.indexOf(ch); if (b < 0) throw new Error('rider: bad tape character ' + ch);
    return { gas: !!(b & 1), back: !!(b & 2), fwd: !!(b & 4), jump: !!(b & 8), brake: false }; }

  var core = { create: create, bot: bot, placeItems: placeItems, pointsText: pointsText, encode: encode, decode: decode,
               STEP: STEP, SUB: SUB, PIECES: Object.keys(PIECES) };
  if (typeof module !== 'undefined' && module.exports) { module.exports = core; return; }
  root.RiderCore = core;

  // ================= the page layer =================
  var kinds = root.__148aiKinds = root.__148aiKinds || {};
  kinds.rider = function (host) {
    var DEF = host.DEF, W = host.W, H = host.H, ctx = host.ctx, G = host.G, input = host.input, P = host.P;
    var game = null, items = null, tape = null, seen = 0;
    var fseed = ((DEF.seed >>> 0) ^ 0x5bd1e995) >>> 0 || 7;                  // the effects' own random source
    function frnd() { fseed = fseed + 0x6D2B79F5 | 0; var t = Math.imul(fseed ^ fseed >>> 15, 1 | fseed);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }
    var fx = { parts: [], pops: [], shake: 0 }, sky = null, soil = null;
    // A player who asked the system for less motion gets no camera shake at all (prefers-reduced-motion): the one place that
    // starts a shake asks, each time, so a change of the setting while playing counts for every shake after it.
    var reduceQuery = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;
    function shake(n) { if (!(reduceQuery && reduceQuery.matches)) fx.shake = Math.max(fx.shake, n); }

    function sync() { var S = game.S; G.world.p = { x: S.x, y: S.y }; G.score = S.score; G.lives = S.lives; }
    function effects() {
      var ev = game.S.events, i;
      for (; seen < ev.length; seen++) {
        var e = ev[seen], d = e.data;
        if (host.emit) host.emit(e);
        if (e.type === 'item') { for (i = 0; i < 10; i++) fx.parts.push({ x: d.x, y: d.y, vx: (frnd() - 0.5) * 300, vy: (frnd() - 0.7) * 300, t: 0.7, c: P.item, gem: true });
          fx.pops.push({ x: d.x, y: d.y - 20, text: pointsText(d.points), t: 0, small: true }); host.tone(990, 0.05); }
        else if (e.type === 'trick') { fx.pops.push({ text: d.label + (d.count > 1 ? ' ×' + d.count : ''), pts: pointsText(d.points), t: 0, big: true }); shake(7);
          for (i = 0; i < 26; i++) fx.parts.push({ x: d.x, y: d.y + 20, vx: (frnd() - 0.5) * 420, vy: (frnd() - 0.9) * 380, t: 0.9, c: i % 2 ? P.item : '#ffffff', gem: true });
          host.tone(880, 0.12); }
        else if (e.type === 'land') { shake(3);
          for (i = 0; i < 8; i++) fx.parts.push({ x: game.S.x - 20 + frnd() * 40, y: game.T.at(game.S.x), vx: (frnd() - 0.5) * 160, vy: -frnd() * 120, t: 0.5, c: host.shade(P.ground, 0.4) }); }
        else if (e.type === 'crash') { shake(12); host.tone(180, 0.15);
          for (i = 0; i < 16; i++) fx.parts.push({ x: d.x, y: d.y, vx: (frnd() - 0.5) * 360, vy: (frnd() - 0.8) * 360, t: 0.6, c: P.enemy }); }
      }
      fx.parts.forEach(function (p) { p.x += p.vx / 60; p.y += p.vy / 60; p.vy += 700 / 60; p.t -= 1 / 60; });
      fx.parts = fx.parts.filter(function (p) { return p.t > 0; }); if (fx.parts.length > 220) fx.parts.splice(0, fx.parts.length - 220);
      fx.pops.forEach(function (p) { p.t += 1 / 60; }); fx.pops = fx.pops.filter(function (p) { return p.t < (p.big ? 1.5 : 0.8); });
    }

    var layer = {
      init: function () {
        if (!items) items = placeItems(DEF);
        game = create(DEF, { items: items }); seen = 0; fx = { parts: [], pops: [], shake: 0 };
        G.world = { p: { x: game.S.x, y: game.S.y }, cam: 0 }; G.lives = game.S.lives;
      },
      update: function () {
        var inp;
        if (tape) { inp = decode(tape.charAt(game.S.steps) || '0'); }
        else inp = { gas: input.right, back: input.left, fwd: input.down, brake: false, jump: host.jumpHeld() };
        game.step(inp);
        if (game.S.jumped && !tape) host.clearJump();
        sync(); effects();
        if (game.S.status === 'won') host.end(true);
        else if (game.S.status === 'lost') host.end(false);
      },
      sense: function () { return game.sense(); },
      state: function () { return game ? game.S : null; },     // the closure's simulation state, for the host's state hash
      // the runtime's save()/restore() carry this too: the rider's state lives here, not in G (runtime.js)
      save: function () { return game.save(); },
      restore: function (o) { game.restore(o); seen = 0; sync(); },
      draw: function () { draw(); },
      api: {
        tape: function (t) { if (typeof t !== 'string') throw new Error('rider: a tape is a string'); tape = t; },
        hash: function () { return game.S.hash; },
        finish: function () { return game.T.finish; },
        shake: function () { return fx.shake; },
        snapshot: function () { var S = game.S; return { x: S.x, y: S.y, a: S.a, steps: S.steps, score: S.score, lives: S.lives, crashes: S.crashes,
          status: S.status, checkpoint: S.checkpoint, items: S.items.length, got: S.items.filter(function (i) { return i.got; }).length,
          events: S.events.map(function (e) { return e.type; }) }; },
        pointsText: pointsText
      }
    };

    // ---- drawing: all in code, in the definition's palette ----
    function gemPath(cx, cy, r) { ctx.beginPath(); ctx.moveTo(cx, cy - r); ctx.lineTo(cx + r * 0.72, cy - r * 0.2); ctx.lineTo(cx, cy + r); ctx.lineTo(cx - r * 0.72, cy - r * 0.2); ctx.closePath(); }
    function ridge(seedK, baseY, amp, stepPx, color, par, cam) {
      ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(0, H); var off = cam * par;
      for (var x = 0; x <= W + stepPx; x += stepPx) {
        var k = Math.floor((x + off) / stepPx), n = Math.sin(k * 12.9898 * seedK) * 43758.5453; n = n - Math.floor(n);
        var mesa = n > 0.62 ? amp * (0.6 + n * 0.6) : amp * n * 0.25, px = x - ((off % stepPx) + stepPx) % stepPx;
        ctx.lineTo(px, baseY); ctx.quadraticCurveTo(px + stepPx / 2, baseY - mesa * 2 - amp * 0.3, px + stepPx, baseY);
      }
      ctx.lineTo(W, H); ctx.fill();
    }
    function outlined(t, x, y, size, fill) {
      ctx.font = '900 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif'; ctx.lineJoin = 'round';
      ctx.lineWidth = size / 5; ctx.strokeStyle = 'rgba(20,16,40,0.9)'; ctx.strokeText(t, x, y); ctx.fillStyle = fill; ctx.fillText(t, x, y);
    }
    function draw() {
      var S = game.S, T = game.T, Pp = game.P, shade = host.shade;
      var cam = Math.max(0, Math.min(S.x - W * 0.32, T.len - W)), camY = Math.min(0, (S.y - 250) * 0.6); G.world.cam = cam;
      ctx.save();
      var sx = fx.shake ? (frnd() - 0.5) * fx.shake : 0, sy = fx.shake ? (frnd() - 0.5) * fx.shake : 0; fx.shake = Math.max(0, fx.shake - 0.5);
      ctx.translate(sx, sy);
      if (!sky) { sky = ctx.createLinearGradient(0, 0, 0, H); sky.addColorStop(0, shade(P.bg, -0.35)); sky.addColorStop(0.6, P.bg); sky.addColorStop(1, shade(P.bg, 0.55));
        soil = ctx.createLinearGradient(0, 300, 0, H + 100); soil.addColorStop(0, P.ground); soil.addColorStop(1, shade(P.ground, -0.6)); }   // made once
      ctx.fillStyle = sky; ctx.fillRect(-20, -20, W + 40, H + 40);
      ctx.fillStyle = 'rgba(255,255,255,0.9)'; ctx.beginPath(); ctx.arc(240 - cam * 0.02, 150, 26, 0, 7); ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,0.18)'; ctx.beginPath(); ctx.arc(240 - cam * 0.02, 150, 44, 0, 7); ctx.fill();
      ridge(1.7, 400, 120, 260, shade(P.bg, -0.2), 0.08, cam); ridge(2.9, 440, 80, 180, shade(P.ground, -0.35), 0.2, cam);
      ridge(4.3, 480, 50, 120, shade(P.ground, -0.5), 0.45, cam);
      ctx.translate(-cam, -camY);
      var i0 = Math.max(0, Math.floor(cam / T.dx) - 1), i1 = Math.min(T.ys.length - 1, Math.ceil((cam + W) / T.dx) + 1), i;
      ctx.beginPath(); ctx.moveTo(i0 * T.dx, H + 400);
      for (i = i0; i <= i1; i++) ctx.lineTo(i * T.dx, Math.min(T.ys[i], H + 400));
      ctx.lineTo(i1 * T.dx, H + 400); ctx.closePath();
      ctx.fillStyle = soil; ctx.fill();
      ctx.beginPath(); var pen = false;
      for (i = i0; i <= i1; i++) { if (T.pits[i]) { pen = false; continue; } if (pen) ctx.lineTo(i * T.dx, T.ys[i]); else { ctx.moveTo(i * T.dx, T.ys[i]); pen = true; } }
      ctx.lineWidth = 9; ctx.strokeStyle = shade(P.ground, 0.45); ctx.lineJoin = 'round'; ctx.stroke(); ctx.lineWidth = 2.5; ctx.strokeStyle = shade(P.ground, -0.7); ctx.stroke();
      T.marks.forEach(function (m) { if (m.piece !== 'gap' || m.x1 < cam - 40 || m.x0 > cam + W + 40) return;       // warning stripes at a gap's edges
        [m.x0 - 6, m.x1 + 2].forEach(function (ex) { var ey = T.rim(ex); ctx.fillStyle = P.enemy; ctx.fillRect(ex, ey, 4, 26); }); });
      var fxx = T.finish, fy = T.at(fxx);
      ctx.fillStyle = '#ffffff'; ctx.fillRect(fxx, fy - 110, 5, 110); ctx.fillStyle = P.enemy;
      ctx.beginPath(); ctx.moveTo(fxx + 5, fy - 110); ctx.lineTo(fxx + 48, fy - 94); ctx.lineTo(fxx + 5, fy - 78); ctx.fill();
      S.items.forEach(function (it, k) { if (it.got || it.x < cam - 40 || it.x > cam + W + 40) return; var by = it.y + Math.sin(S.steps / 14 + k) * 5;
        gemPath(it.x, by, 17); ctx.fillStyle = P.item; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = shade(P.item, -0.55); ctx.stroke();
        gemPath(it.x - 3, by - 3, 7); ctx.fillStyle = 'rgba(255,255,255,0.7)'; ctx.fill(); });
      if (!(S.inv > 0 && Math.floor(S.inv * 10) % 2)) {
        ctx.save(); ctx.translate(S.x, S.y); ctx.rotate(S.a);
        [-1, 1].forEach(function (side) { ctx.save(); ctx.translate(side * Pp.half, Pp.drop); ctx.rotate(S.wheelRot);
          ctx.lineWidth = 5; ctx.strokeStyle = '#1f1b33'; ctx.beginPath(); ctx.arc(0, 0, Pp.r - 2, 0, 7); ctx.stroke();
          ctx.lineWidth = 1.5; ctx.strokeStyle = '#a6abc8';
          for (var k = 0; k < 5; k++) { ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(Math.cos(k * 1.2566) * (Pp.r - 4), Math.sin(k * 1.2566) * (Pp.r - 4)); ctx.stroke(); }
          ctx.restore(); });
        ctx.lineWidth = 5; ctx.lineCap = 'round'; ctx.strokeStyle = shade(P.player, 0.25); ctx.beginPath();
        ctx.moveTo(-Pp.half, Pp.drop); ctx.lineTo(-4, -2); ctx.lineTo(Pp.half - 6, -4); ctx.lineTo(Pp.half, Pp.drop);
        ctx.moveTo(-4, -2); ctx.lineTo(6, Pp.drop - 2); ctx.lineTo(-Pp.half, Pp.drop); ctx.stroke();
        ctx.strokeStyle = '#1f1b33'; ctx.lineWidth = 4; ctx.beginPath(); ctx.moveTo(Pp.half - 8, -4); ctx.lineTo(Pp.half - 12, -18); ctx.lineTo(Pp.half - 2, -20); ctx.stroke();
        ctx.strokeStyle = shade(P.player, -0.45); ctx.lineWidth = 7; ctx.beginPath(); ctx.moveTo(-6, -8); ctx.lineTo(4, 6); ctx.lineTo(6, Pp.drop - 2); ctx.stroke();
        ctx.strokeStyle = P.player; ctx.lineWidth = 12; ctx.beginPath(); ctx.moveTo(-6, -10); ctx.lineTo(2, -30); ctx.stroke();
        ctx.strokeStyle = '#f0c9a0'; ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(2, -28); ctx.lineTo(Pp.half - 12, -18); ctx.stroke();
        ctx.fillStyle = P.item; ctx.beginPath(); ctx.arc(6, -42, 12, 0, 7); ctx.fill(); ctx.lineWidth = 2.5; ctx.strokeStyle = '#1f1b33'; ctx.stroke();
        ctx.fillStyle = '#1f1b33'; ctx.fillRect(9, -45, 9, 6);
        ctx.restore();
      }
      fx.parts.forEach(function (p) { ctx.globalAlpha = Math.max(0, Math.min(1, p.t * 2)); ctx.fillStyle = p.c;
        if (p.gem) { gemPath(p.x, p.y, 6); ctx.fill(); } else ctx.fillRect(p.x - 3, p.y - 3, 6, 6); });
      ctx.globalAlpha = 1; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.direction = DEF.dir;
      fx.pops.forEach(function (p) { if (!p.small) return; ctx.globalAlpha = Math.max(0, 1 - p.t / 0.8); outlined(p.text, p.x, p.y - p.t * 50, 22, '#ffffff'); ctx.globalAlpha = 1; });
      ctx.translate(cam, camY);
      fx.pops.forEach(function (p) { if (!p.big) return; var k = Math.min(1, p.t / 0.18), sc = 1 + 0.35 * Math.sin(k * Math.PI) * (1 - k) - (1 - k) * 0.4;
        ctx.save(); ctx.globalAlpha = p.t > 1.1 ? Math.max(0, 1 - (p.t - 1.1) / 0.4) : 1; ctx.translate(W / 2, 150); ctx.scale(sc, sc); ctx.rotate(-0.05);
        ctx.textAlign = 'center'; ctx.direction = DEF.dir; outlined(p.text + '   ' + p.pts, 0, 0, 44, '#fff8d6'); ctx.restore(); });
      var bx = W / 2 - 160, bw = 320, by = 72, prog = Math.min(1, S.x / T.finish);   // left to right, the way the track runs
      ctx.lineCap = 'round'; ctx.lineWidth = 9; ctx.strokeStyle = 'rgba(20,16,40,0.85)'; ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(bx + bw, by); ctx.stroke();
      ctx.lineWidth = 5; ctx.strokeStyle = '#ffffff'; ctx.stroke();
      ctx.fillStyle = P.enemy; T.marks.forEach(function (m) { if (m.piece === 'gap') ctx.fillRect(bx + bw * Math.min(1, m.x0 / T.finish) - 3, by - 6, 6, 12); });
      ctx.fillStyle = P.item; ctx.beginPath(); ctx.arc(bx + bw * prog, by, 9, 0, 7); ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = '#1f1b33'; ctx.stroke();
      ctx.restore();
    }
    return layer;
  };
})(typeof window !== 'undefined' ? window : this);
