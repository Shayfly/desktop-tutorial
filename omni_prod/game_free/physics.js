/* 148AI Studio Physics: the parts of a game that feel good or bad before anyone looks at them, written once and tuned.
 *
 *   Studio.tiles(rows, size)            a tile map from lines of text ('#' solid, 'B' brick, '?' question block, anything else empty)
 *   Studio.moveBody(body, dx, dy, map)  move a box {x, y, w, h} through the map, one axis at a time; sets body.onGround, body.hitHead, body.hitWall
 *   Studio.platformer(body, input, dt, cfg)  the run-and-jump controller of a classic platformer: acceleration and friction, a jump whose height follows how long
 *                                       the button is held, coyote time (a jump just after leaving a ledge still works), a jump buffer (pressed just before landing),
 *                                       separate rise and fall gravity, a terminal speed. Returns {jumped, landed, bumped (the tile hit from below)}.
 *   Studio.ball(ball, dt, cfg)          a ball {x, y, vx, vy, r}: gravity, bounce, rolling friction, a floor, and walls.
 *   Studio.overlap(a, b), Studio.dist(a, b), Studio.approach(v, target, step)
 * All of it is deterministic: it uses only its arguments and dt.
 */
(function () {
  'use strict';
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function approach(v, target, step) { return v < target ? Math.min(target, v + step) : Math.max(target, v - step); }
  function tiles(rows, size) {
    var h = rows.length, w = rows.reduce(function (m, r) { return Math.max(m, r.length); }, 0);
    var map = { rows: rows.map(function (r) { return r.split(''); }), size: size, w: w, h: h };
    map.at = function (tx, ty) { return ty < 0 ? '.' : (ty >= h ? '.' : (map.rows[ty][tx] || '.')); };
    map.solid = function (tx, ty) { if (tx < 0 || tx >= w) return true; var ch = map.at(tx, ty); return ch === '#' || ch === 'B' || ch === '?' || ch === 'X'; };
    map.set = function (tx, ty, ch) { if (ty >= 0 && ty < h && tx >= 0 && tx < w) map.rows[ty][tx] = ch; };
    map.find = function (ch) { var out = []; for (var y = 0; y < h; y++) for (var x = 0; x < w; x++) if (map.rows[y][x] === ch) out.push({ x: x, y: y }); return out; };
    return map;
  }
  function moveBody(b, dx, dy, map) {
    var S = map.size; b.onGround = false; b.hitHead = null; b.hitWall = 0;
    b.x += dx;
    if (dx !== 0) { var x0 = Math.floor(b.x / S), x1 = Math.floor((b.x + b.w - 0.001) / S), y0 = Math.floor(b.y / S), y1 = Math.floor((b.y + b.h - 0.001) / S);
      for (var ty = y0; ty <= y1; ty++) for (var tx = x0; tx <= x1; tx++) if (map.solid(tx, ty)) { if (dx > 0) b.x = tx * S - b.w; else b.x = (tx + 1) * S; b.hitWall = dx > 0 ? 1 : -1; b.vx = 0; x0 = x1 = -999; } }
    b.y += dy;
    if (dy !== 0) { var xa = Math.floor(b.x / S), xb = Math.floor((b.x + b.w - 0.001) / S), ya = Math.floor(b.y / S), yb = Math.floor((b.y + b.h - 0.001) / S), done = false;
      for (var ty2 = ya; ty2 <= yb && !done; ty2++) for (var tx2 = xa; tx2 <= xb && !done; tx2++) if (map.solid(tx2, ty2)) {
        if (dy > 0) { b.y = ty2 * S - b.h; b.onGround = true; } else { b.y = (ty2 + 1) * S; b.hitHead = { x: tx2, y: ty2, ch: map.at(tx2, ty2) }; } b.vy = 0; done = true; } }
    return b;
  }
  var PLATFORMER = { accel: 2600, friction: 2200, maxSpeed: 250, runBoost: 1.45, jump: 640, gravityUp: 1500, gravityDown: 2300, maxFall: 760, coyote: 0.1, buffer: 0.12, cut: 0.45 };
  function platformer(b, input, dt, cfg) {
    var C = cfg ? Object.assign({}, PLATFORMER, cfg) : PLATFORMER, ev = { jumped: false, landed: false, bumped: null };
    b.coyote = b.coyote === undefined ? 0 : b.coyote; b.buffer = b.buffer === undefined ? 0 : b.buffer; b.vx = b.vx || 0; b.vy = b.vy || 0; b.face = b.face || 1;
    var max = C.maxSpeed * (input.action2 ? C.runBoost : 1), dir = input.x;
    if (Math.abs(dir) > 0.1) { b.vx = approach(b.vx, dir * max, C.accel * dt * (Math.sign(dir) !== Math.sign(b.vx) && b.vx ? 1.8 : 1)); b.face = dir > 0 ? 1 : -1; }
    else b.vx = approach(b.vx, 0, C.friction * dt);
    var was = !!b.onGround; b.coyote = was ? C.coyote : Math.max(0, b.coyote - dt);
    if (input.pressed('action') || input.pointerJump) b.buffer = C.buffer; else b.buffer = Math.max(0, b.buffer - dt);
    if (b.buffer > 0 && b.coyote > 0) { b.vy = -C.jump; b.coyote = 0; b.buffer = 0; ev.jumped = true; b.onGround = false; }
    if (!input.action && b.vy < 0 && !ev.jumped) b.vy += C.gravityUp * C.cut * 2 * dt;              // let go early: a short hop
    b.vy = Math.min(C.maxFall, b.vy + (b.vy < 0 ? C.gravityUp : C.gravityDown) * dt);
    return ev;
  }
  // call after platformer(): moves the body through the map and fills the events that need the map
  function stepBody(b, dt, map, ev) {
    var wasAir = !b.onGround; moveBody(b, b.vx * dt, 0, map); var vyBefore = b.vy; moveBody(b, 0, b.vy * dt, map);
    if (b.onGround && wasAir && vyBefore > 120 && ev) ev.landed = true; if (b.hitHead && ev) ev.bumped = b.hitHead; return ev;
  }
  var BALL = { gravity: 1300, bounce: 0.62, floor: 0, roll: 0.35, air: 0.02, left: -Infinity, right: Infinity };
  function ball(b, dt, cfg) {
    var C = cfg ? Object.assign({}, BALL, cfg) : BALL, hit = null;
    b.vy += C.gravity * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.vx *= (1 - C.air * dt * 60 * 0.1);
    if (b.y + b.r >= C.floor) { b.y = C.floor - b.r; if (Math.abs(b.vy) > 60) { b.vy = -b.vy * C.bounce; hit = 'floor'; } else b.vy = 0; b.vx *= Math.max(0, 1 - C.roll * dt * 3); }
    if (b.x - b.r < C.left) { b.x = C.left + b.r; b.vx = -b.vx * C.bounce; hit = 'wall'; } if (b.x + b.r > C.right) { b.x = C.right - b.r; b.vx = -b.vx * C.bounce; hit = 'wall'; }
    b.rot = (b.rot || 0) + b.vx * dt / Math.max(4, b.r); return hit;
  }
  function overlap(a, b) { return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y; }
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }
  window.StudioPhysics = { tiles: tiles, moveBody: moveBody, platformer: platformer, stepBody: stepBody, ball: ball, overlap: overlap, dist: dist, approach: approach, clamp: clamp };
})();
