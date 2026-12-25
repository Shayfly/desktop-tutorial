/* 148AI Studio Physics: the parts of a game that feel good or bad before anyone looks at them, written once and tuned.
 *
 *   Studio.tiles(rows, size)            a tile map from lines of text ('#' solid, 'B' brick, '?' question block, anything else empty)
 *   Studio.moveBody(body, dx, dy, map)  move a box {x, y, w, h} through the map, one axis at a time; sets body.onGround, body.hitHead, body.hitWall
 *   Studio.platformer(body, input, dt, cfg)  the run-and-jump controller of a classic platformer: acceleration and friction, a jump whose height follows how long
 *                                       the button is held, coyote time (a jump just after leaving a ledge still works), a jump buffer (pressed just before landing),
 *                                       separate rise and fall gravity, a terminal speed. Returns {jumped, landed, bumped (the tile hit from below)}.
 *   Studio.ball(ball, dt, cfg)          a ball {x, y, vx, vy, r}: gravity, bounce, rolling friction, a floor, and walls.
 *   Studio.overlap(a, b), Studio.dist(a, b), Studio.approach(v, target, step)
 *   Studio.actor(g, role, options)      one character: its movement and the motions Google drew for it, kept together (below)
 *   Studio.foes(g, options)             the opponents the game plays: they come near, strike in turns and step back (below)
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
  // ---- the actor (2026-12-25): one character's movement and motions kept together. A game that names a state for one step and moves the character by itself shows a figure that slides in its standing
  // picture, a punch cut after a frame, a blow that lands before the arm does. Nothing is drawn or animated here: it only chooses which of Google's motions plays, and from which of its frames.
  //   - walk and run come from the ground REALLY covered in the step: who moves is never shown standing, who is stopped by an edge does not walk on the spot;
  //   - a strike is shown from at most `windup` seconds before Google's frame of contact (a clip can take a second to get there; a press is answered now), ev.contact is said once, on that frame,
  //     and `follow` seconds later the character is free; a press that comes too early is kept for BUFFER seconds; a blow taken stops the strike, and what had not landed never lands.
  // The seconds below are choices, not measured on real players. Tests: tests/test_game_actor.py, tests/test_game_free_motion_browser.py. Mutations: tests/negative_controls/game_actor.json.
  var ACTOR = { walk: 190, run: 0, accel: 2200, friction: 2600, windup: 0.16, follow: 0.26, moving: 0.25, left: -Infinity, right: Infinity, top: -Infinity, bottom: Infinity, jump: 620, gravity: 1700, tall: 0 };
  var BUFFER = 0.2, CHAIN = 0.1, STILL = 0.08, TURN = 0.3, STUN = 0.45, FALL_MAX = 1.6, LIE = 0.6, RISE = 1.2, PUSH = 300, PUSH_FRICTION = 1200, SLOW = 12, JUMP_CUT = 40, DEAD = 0.1, TRACKS = 8, made = 0;
  // what a word plays: the first of these the character has a motion for (its video was refused, or its kind never had one)
  var PLAYS = { idle: ['idle'], walk: ['walk', 'run'], run: ['run', 'walk'], jump: ['jump'], block: ['block'], crouch: ['crouch'], win: ['win'], hit: ['hit'], fall: ['fall', 'hit'], 'get-up': ['get-up'],
                punch: ['strike-a', 'attack', 'strike-b'], kick: ['strike-b', 'strike-a', 'attack'], 'strike-a': ['strike-a', 'attack', 'strike-b'], 'strike-b': ['strike-b', 'strike-a', 'attack'],
                attack: ['attack', 'strike-a', 'strike-b'], action: ['strike-a', 'attack', 'strike-b'], special: ['special', 'strike-a', 'attack'], 'throw': ['strike-b', 'strike-a', 'attack'] };
  var SPORT_KICK = ['strike-a', 'strike-b', 'attack'];      // in a ball game Google is asked for a kick as strike-a and for a throw as strike-b (game_motion.SPORT_STRIKES): the option sport
  var NOT_A_STRIKE = ['idle', 'walk', 'run', 'jump', 'block', 'crouch', 'win', 'hit', 'fall', 'get-up'], HELD = ['block', 'crouch', 'win'];
  // where a body is and what a strike covers, in shares of the character's height (`tall`): [how far in front of his feet, from this high, to this high]. Choices, not measured on Google's pictures
  // JUMP: how high he jumps, so that at the top he is over a kick (0.7) and a punch (0.88)
  var BODY = 0.15, LOW = 0.54, JUMP = 0.95, REACH = { punch: [0.5, 0.55, 0.88], 'strike-a': [0.5, 0.55, 0.88], action: [0.5, 0.55, 0.88], 'throw': [0.5, 0.55, 0.88], kick: [0.6, 0, 0.7], 'strike-b': [0.6, 0, 0.7], attack: [0.6, 0.2, 0.9], special: [0.75, 0.1, 0.95] };
  function actor(g, role, o) {
    function no(m) { throw new Error('Studio.actor: ' + m); }
    function number(v, name, least) { if (typeof v !== 'number' || v !== v || v < least) no(name + ' must be a number' + (least === 0 ? ' from 0' : '')); return v; }
    function options(p, names, where) { Object.keys(p).forEach(function (k) { if (names.indexOf(k) < 0) no(where + ': unknown option ' + k + '; options: ' + names.join(', ')); }); }
    if (!g || typeof g.poseRole !== 'function' || typeof role !== 'string' || !role) no('call Studio.actor(g, "the role of a sprite", {x, y})');
    options(o || {}, ['x', 'y', 'face', 'id', 'sport', 'above'].concat(Object.keys(ACTOR)), 'Studio.actor');
    var C = Object.assign({}, ACTOR, o || {}); ['x', 'y'].concat(Object.keys(ACTOR)).forEach(function (k) { number(C[k], k, ['x', 'y', 'left', 'right', 'top', 'bottom'].indexOf(k) < 0 ? 0 : -Infinity); });
    if (C.tall && (!o || o.jump === undefined)) C.jump = Math.sqrt(2 * C.gravity * JUMP * C.tall);
    if (C.left > C.right || C.top > C.bottom) no('left must not be beyond right, nor top beyond bottom');
    var a = { role: role, limits: C, strikes: 0, blows: 0, wall: 0, share: 1 }, name = (C.id === undefined ? 'actor-' + (made += 1) : C.id), ends = 0, rise, act, want, held, gait, still, slowFor, goX, goY, fast, went, looked, pushX, lastX, lastY, airSince;

    // a new round, a respawn: standing at (x, y), nothing begun, nothing kept
    a.place = function (x, y, face) {
      a.x = number(x, 'x', -Infinity); a.y = number(y, 'y', -Infinity); a.vx = a.vy = a.lift = rise = 0; if (face !== undefined && face !== 1 && face !== -1) no('face is 1 or -1');
      a.face = face || a.face || 1; a.dir = { x: a.face, y: 0 }; a.state = gait = 'idle'; a.busy = a.down = a.air = false; act = want = held = airSince = null; still = STILL; slowFor = 0; pushX = goX = goY = 0; fast = went = looked = false; lastX = a.x; lastY = a.y; ends = (ends + 1) % TRACKS; };          // another track of the kit's: a strike he was in is not played on
    a.place(C.x, C.y, C.face);

    // the motion a word plays on this character: { state, own, seconds, hitAt }. Without one he is shown standing, or in the still pose of a game that has no videos (`pose`)
    function find(word, pose) {
      var names = word === 'kick' && C.sport ? SPORT_KICK : PLAYS[word] || [word], m;
      for (var i = 0; i < names.length; i++) { m = g.motionInfo(role, names[i]); if (m && m.own) return { state: names[i], own: true, seconds: m.seconds, hitAt: m.hitAt }; }
      return { state: g.motionInfo(role, 'idle') ? 'idle' : pose || 'idle', own: false, seconds: 0, hitAt: null }; }
    function known(word) { if (typeof word !== 'string') no('a motion is named by a word'); if (!Object.prototype.hasOwnProperty.call(PLAYS, word)) g.poseRole(role, word, 0); }      // a move of the role's own; a word the kit does not know is its error, at once
    // lead(motion): how far into the motion it is shown from. The millionth keeps a frame that starts exactly now from being rounded to the one before it.
    function begin(kind, word, pose, lead) { var m = find(word, pose), l = m.own ? Math.max(0, lead(m)) : 0; act = { kind: kind, word: word, m: m, start: g.time, since: g.time - l - 1e-6, lead: l }; }
    function whole() { return 0; }
    function strike(q) {
      var l = Math.hypot(goX, goY); if (looked) a.dir = { x: a.face, y: 0 }; else if (l) { a.dir = { x: goX / l, y: goY / l }; if (Math.abs(goX) > DEAD * l) a.face = goX > 0 ? 1 : -1; }          // he who turns and strikes in one step strikes the way he turned
      begin('strike', q.word, 'action', whole);
      act.at = q.windup; if (act.m.own && act.m.hitAt !== null) act.since = act.start + q.windup - act.m.hitAt - 1e-6;      // a warning longer than the clip's own: its first frame is held (pose), then it plays
      act.end = act.at + q.follow; act.moving = q.moving; act.landed = false; act.firm = q.firm; a.strikes += 1; }

    // this way for this step: x, y are -1..1 (input.x, input.y); y is for a pitch or a street seen from above
    a.go = function (x, y, run) { goX = clamp(number(x, 'go x', -Infinity), -1, 1); goY = clamp(number(y === undefined ? 0 : y, 'go y', -Infinity), -1, 1); var n = Math.hypot(goX, goY); if (n < DEAD) goX = goY = 0; if (n > 1) { goX /= n; goY /= n; } fast = !!run; went = true; };
    // a strike, or a move of the role's own. true: it began; false: he is busy, and the press is kept for a moment (on the ground it is not)
    a.act = function (word, p) {
      known(word); if (NOT_A_STRIKE.indexOf(word) >= 0) no('act is for a strike or a move of the role, not ' + word); p = p || {}; options(p, ['windup', 'follow', 'moving', 'firm'], 'act'); var q = { word: word, left: BUFFER, firm: !!p.firm };          // firm: it begins also in the middle of a blow taken, and until it lands a blow does not stop it
      ['windup', 'follow', 'moving'].forEach(function (k) { q[k] = number(p[k] === undefined ? C[k] : p[k], k, 0); });
      if (q.firm && act && act.kind === 'hurt') { act = null; pushX = 0; ends = (ends + 1) % TRACKS; }
      if (!act) { strike(q); return true; }
      if (!a.down) want = q; return false; };
    a.hold = function (word) { known(word); if (HELD.indexOf(word) < 0) no('hold takes block, crouch or win, not ' + word); if (!held || held.word !== word) held = { word: word, since: g.time - 1e-6 }; held.now = true; };      // kept while it is called in every step: 'block', 'crouch', 'win'
    // a jump: true when it began. The kit takes him up and down: a.lift is how high he is above his feet's place (x, y), which go on being his place on the ground
    a.jump = function (speed) { if (act || held && held.now || a.air || a.lift > 0) return false; rise = number(speed === undefined ? C.jump : speed, 'jump', 0); a.lift = rise > 0 ? 1e-6 : 0; return rise > 0; };
    a.lookAt = function (x) { looked = true; if (!act && Math.abs(number(x, 'lookAt', -Infinity) - a.x) > 1) a.face = x > a.x ? 1 : -1; };          // never turns in the middle of a strike, a blow or a fall
    // a blow taken. false: he is on the ground or getting up, and nothing happened
    a.hurt = function (p) {
      p = p || {}; options(p, ['dir', 'push', 'stun', 'down', 'out'], 'hurt'); if (p.dir !== undefined && p.dir !== 1 && p.dir !== -1) no('hurt: dir is 1 or -1');
      var push = number(p.push === undefined ? PUSH : p.push, 'push', 0), stun = number(p.stun === undefined ? STUN : p.stun, 'stun', 0);
      if (!a.down) a.blows += 1; if (act && act.firm && !act.landed && !p.down && !p.out) return true;          // a firm strike goes on: he takes the blow and is not stopped
      if (a.down) return false;
      want = null; a.vx = a.vy = 0; pushX = (p.dir || -a.face) * push; a.down = !!(p.down || p.out);
      if (a.down) { begin('down', 'fall', null, whole); act.end = p.out ? Infinity : Math.max(push / PUSH_FRICTION, Math.min(FALL_MAX, act.m.seconds) + (act.m.own && act.m.state !== 'fall' ? 0 : LIE)); } else { begin('hurt', 'hit', null, whole); act.end = Math.max(stun, push / PUSH_FRICTION); }      // pushed back, he is not free before he has stopped
      a.state = act.kind; a.busy = true; return true; };

    function tall(where) { if (!(C.tall > 0)) no(where + ' needs the option tall: how tall he is drawn, in units'); return C.tall; }
    // where he can be hit: a box around him, lower while he crouches, higher in a jump; null on the ground and while he gets up
    a.body = function () { var t = tall('body'), h = a.state === 'crouch' ? t * LOW : t; return a.down ? null : { x: a.x - BODY * t, y: a.y - a.lift - h, w: 2 * BODY * t, h: h }; };
    // seen from above: how far the target's place on the ground is, ahead of him or beside him; what lies behind him only at his feet
    function ground(target, b, ball, reach, near) {
      var r = ball ? b.r : typeof target.body === 'function' ? BODY * target.limits.tall : 0, x = ball ? b.x : r ? target.x : clamp(a.x, b.x, b.x + b.w), y = ball ? b.y : r ? target.y : clamp(a.y, b.y, b.y + b.h), dx = x - a.x, dy = y - a.y, d = Math.hypot(dx, dy);
      if (d >= reach + r || dx * a.dir.x + dy * a.dir.y < -near - r) return null; var k = d ? Math.max(0, d - r) / d : 0;
      return { x: a.x + dx * k, y: a.y + dy * k, blocked: target.state === 'block' && target.dir.x * dx + target.dir.y * dy <= 0 }; }
    // does this strike reach the target (an actor, a box {x, y, w, h} from its top-left corner, or a ball {x, y, r})? Asked on the step of ev.contact. null, or { x, y: where they meet, blocked }
    a.hits = function (target, p) {
      p = p || {}; options(p, ['word', 'reach', 'low', 'high'], 'hits'); var word = p.word || act && act.word, t = tall('hits'); if (!word) no('hits is asked on the step of ev.contact, or with {word}'); known(word); if (NOT_A_STRIKE.indexOf(word) >= 0) no('hits: ' + word + ' is not a strike');
      var R = Object.prototype.hasOwnProperty.call(REACH, word) ? REACH[word] : REACH.attack, reach = number(p.reach === undefined ? R[0] * t : p.reach, 'reach', 0), low = number(p.low === undefined ? R[1] * t : p.low, 'low', 0), high = number(p.high === undefined ? R[2] * t : p.high, 'high', 0);
      if (high <= low) no('hits: high must be above low'); if (C.above && (p.low !== undefined || p.high !== undefined)) no('hits: low and high are for a game seen from the side');
      if (!target || typeof target !== 'object') no('hits(target): an actor, a box {x, y, w, h} or a ball {x, y, r}'); if (target === a) return null;
      var arm = { x: a.face > 0 ? a.x : a.x - reach, y: a.y - a.lift - high, w: reach, h: high - low }, b = typeof target.body === 'function' ? target.body() : target, ball = b && b.r !== undefined; if (!b) return null;
      number(b.x, 'the target x', -Infinity); number(b.y, 'the target y', -Infinity); if (ball) number(b.r, 'the target r', 0); else { number(b.w, 'the target w', 0); number(b.h, 'the target h', 0); }
      if (C.above) return ground(target, b, ball, reach, BODY * t);
      var x, y; if (ball) { x = clamp(b.x, arm.x, arm.x + arm.w); y = clamp(b.y, arm.y, arm.y + arm.h); if (Math.hypot(b.x - x, b.y - y) >= b.r) return null; }
      else { if (!overlap(arm, b)) return null; x = a.face > 0 ? Math.min(arm.x + arm.w, Math.max(b.x, a.x)) : Math.max(arm.x, Math.min(b.x + b.w, a.x)); y = (Math.max(arm.y, b.y) + Math.min(arm.y + arm.h, b.y + b.h)) / 2; }
      return { x: x, y: y, blocked: target.state === 'block' && target.face === -a.face }; };

    // once in every update, after go, act, hold and lookAt: moves him and says what happened in this step: { began, contact, ended }, each a word or null. contact: the arm or the foot is there NOW
    a.update = function (dt) {
      number(dt, 'update(dt)', 0); var had = !!act, ev = { began: null, contact: null, ended: null }, t = act ? g.time - act.start + 1e-6 : 0;
      if (act && act.kind === 'strike') {
        if (!act.said) { act.said = true; ev.began = act.word; }
        if (!act.landed && t >= act.at) { act.landed = true; ev.contact = act.word; }
        else if (act.landed && (t >= act.end || want && t >= act.at + CHAIN)) { ev.ended = act.word; act = null; }
      } else if (act && t >= act.end) {
        if (act.kind === 'down') { ends = (ends + 1) % TRACKS; begin('up', 'get-up', null, function (m) { return m.seconds - RISE; }); act.end = act.m.own ? act.m.seconds - act.lead : 0.3; }
        else { ev.ended = act.word; act = null; a.down = false; pushX = 0; } }
      if (had && !act && !want) ends = (ends + 1) % TRACKS;      // his strike or blow is over NOW: the next motion is another track of the kit's, which would else play the old clip to its end while he walks
      if (want && !act) { strike(want); act.said = true; ev.began = want.word; want = null; } else if (want && (want.left -= dt) <= 0) want = null;
      if (held && (!held.now || a.air || a.lift > 0)) held = null;          // nobody crouches or guards in the air
      var share = act ? (act.kind === 'strike' ? act.moving : 0) : held ? 0 : 1, top = (fast && C.run ? C.run : C.walk) * share * a.share, k = (goX || goY) && share ? C.accel : C.friction;
      if (a.wall && goX * a.wall > 0) goX = 0; a.wall = 0;          // somebody stands there: he does not walk on the spot against him
      var steered = !went && !a.vx && !a.vy, dx = a.x - lastX, dy = a.y - lastY;          // steered: the game moves him itself (a body of Studio.platformer, a team-mate): the ground since the last step
      if (steered) { if (Math.hypot(dx, dy) > JUMP_CUT) dx = dy = 0; if (airSince !== null) dy = 0; }                      // put somewhere else, not walked there
      else { a.vx = approach(a.vx, goX * top, k * dt); a.vy = approach(a.vy, goY * top, k * dt); dx = a.x; dy = a.y;
        a.x = clamp(a.x + a.vx * dt, Math.min(C.left, a.x), Math.max(C.right, a.x)); a.y = clamp(a.y + a.vy * dt, Math.min(C.top, a.y), Math.max(C.bottom, a.y)); dx = a.x - dx; dy = a.y - dy; if (!dx) a.vx = 0; if (!dy) a.vy = 0; }      // an edge stops him; who was put beyond it (an opponent who comes in from outside) may only come in
      if (pushX) { a.x = clamp(a.x + pushX * dt, Math.min(C.left, a.x), Math.max(C.right, a.x)); pushX = approach(pushX, 0, PUSH_FRICTION * dt); }
      lastX = a.x; lastY = a.y; var speed = dt ? Math.hypot(dx, dy) / dt : 0;
      if (a.lift > 0) { a.lift = Math.max(0, a.lift + rise * dt - C.gravity * dt * dt / 2); rise -= C.gravity * dt; }
      if (!act) { var l = Math.hypot(goX, goY); if (looked) a.dir = { x: a.face, y: 0 }; else if (l) a.dir = { x: goX / l, y: goY / l }; else if (steered && speed > SLOW) a.dir = { x: dx / speed / dt, y: dy / speed / dt }; }      // the way he heads: what a kick on a pitch seen from above goes by
      if (!act && !looked && Math.abs(dx) > SLOW * dt) a.face = dx > 0 ? 1 : -1;
      var quick = C.run > C.walk && speed > C.walk + (C.run - C.walk) * (gait === 'run' ? 0.25 : 0.5); slowFor = quick || !fast ? 0 : slowFor + dt;          // who runs and turns is slow for a few steps: he goes on running
      if (speed > SLOW) { still = 0; gait = quick || gait === 'run' && fast && slowFor < TURN ? 'run' : 'walk'; }      // a band between them, so that they do not flicker
      else if ((still += dt) >= STILL) gait = 'idle';
      if (!a.air && !(a.lift > 0)) airSince = null; else if (airSince === null) airSince = g.time - 1e-6;
      a.state = act ? act.kind : held ? held.word : airSince !== null ? 'jump' : gait; a.busy = !!act;
      if (held) held.now = false; goX = goY = 0; fast = went = looked = false; a.share = 1; return ev; };

    // the motion he is in: { state, since } for g.poseRole and g.drawSprite. A motion that goes round has no `since`: its frame is the game clock's
    a.pose = function () {
      if (act) return { state: act.m.state, since: act.m.own ? Math.min(act.since, g.time) : undefined };
      var m = find(held ? held.word : airSince !== null ? 'jump' : gait, held ? null : airSince !== null ? 'jump' : gait === 'idle' ? null : 'walk');
      return { state: m.state, since: !m.own ? undefined : held ? held.since : airSince !== null ? airSince : undefined }; };
    a.draw = function (c, h, p, fallback) {
      var s = a.pose(), q = Object.assign({ face: a.face }, p || {}, { id: name + ':' + ends }); if (s.since !== undefined) q.since = s.since;
      if (!window.__art && typeof fallback !== 'function') no('draw(c, height, options, function (c) { draw him here }): this game has no generated pictures, so without the function nobody is seen');
      g.actorDraws = true; try { return g.drawSprite(c, g.poseRole(role, s.state, g.time), a.x, a.y - a.lift, h, q, fallback); } finally { g.actorDraws = false; } };
    return a; }
  window.StudioPhysics.actor = actor;
  // A team on a pitch seen from above (2026-12-25), its goals at the left and the right end: only the nearest one goes for the ball, the others keep the shape they were placed in and move with the play, the keeper
  // stays in his goal. It steers actors, nothing more: every run and every kick is the actor's, and the ball leaves the foot on the step Google's foot meets it. Distances and the speed of the ball are shares of the
  // pitch, so that a match is much the same on every screen; a long, low pitch still leaves the person more room than a square one. Tests: tests/test_game_team.py.
  var TEAM = { dir: 1, pitch: null, goal: 0, shoot: 0.26, windup: 0.22, miss: 0.35, rest: 0.6, power: 0.62, tackle: 0.35, keeper: 0.6 };          // shoot: from how far (he shoots on his next touch), power: how fast a shot is, in lengths of the pitch (a second); miss: how wide of the spot he meant, in halves of the goal; tackle: seconds beside the man with the ball until it is his; keeper: 0 to 1, how well he reads a shot
  var DRAG = 0.9, CARRY = 0.88, KICKOFF = 1.2;          // the grass slows the ball; who runs with it is slower than who runs after him; seconds in which only the side that kicks off may go to the ball
  function team(g, o) {
    function no(m) { throw new Error('Studio.team: ' + m); }
    var C = Object.assign({}, TEAM, o || {}), P = C.pitch, men = [], homes = [], chaser = null, duel = 0;
    Object.keys(o || {}).forEach(function (n) { if (!(n in TEAM)) no('unknown option ' + n + '; options: ' + Object.keys(TEAM).join(', ')); });
    if (C.dir !== 1 && C.dir !== -1) no('dir is 1 (they attack the right goal) or -1');
    if (!P || ['x', 'y', 'w', 'h'].some(function (n) { return typeof P[n] !== 'number' || P[n] !== P[n]; }) || !(P.w > 0 && P.h > 0)) no('pitch is {x, y, w, h}');
    ['goal', 'shoot', 'windup', 'miss', 'rest', 'power', 'tackle', 'keeper'].forEach(function (n) { if (typeof C[n] !== 'number' || !(C[n] >= 0)) no(n + ' must be a number from 0'); }); if (C.keeper > 1) no('keeper is 0 to 1'); if (!(C.goal > 0)) no('goal is the width of the goal mouth in units');
    var midX = P.x + P.w / 2, midY = P.y + P.h / 2, theirs = C.dir > 0 ? P.x + P.w : P.x, ours = C.dir > 0 ? P.x : P.x + P.w;
    function away(a, x, y) { return Math.hypot(a.x - x, a.y - y); }
    function player(a) { if (!a || !a.limits || !a.limits.above || !(a.limits.tall > 0)) no('every player is a Studio.actor with tall and above: true'); }
    function nearer(list, a, b) { return list.some(function (r) { return r !== a && !r.down && away(r, b.x, b.y) < away(a, b.x, b.y); }); }
    function to(a, x, y, near, run) { var d = away(a, x, y); if (d <= (a.vx || a.vy || near === 1 ? near : near + a.limits.tall * 0.35)) return;          // who stands does not set out for half a step, unless it is to the ball
      var k = Math.min(1, d / (a.limits.tall * 0.4)); a.go((x - a.x) / d * k, (y - a.y) / d * k, run); }
    // he has the ball: it goes on just ahead of him the way he runs, and while his leg goes back it waits at his foot. Every step, for the person's player too. others: those who are after the same ball; it is his who is nearest to it
    function touch(a, b, others) {
      player(a); if (b.held && b.held !== a) return false;          // in the keeper's hands: nobody takes it from him
      var T = a.limits.tall, v = Math.hypot(a.vx, a.vy), strike = a.state === 'strike';
      if (!a.busy && away(a, b.x, b.y) < T * 0.8 + b.r && !nearer(others || [], a, b)) a.share = CARRY;          // the whole run, not only the steps on which he touches it
      if (a.down || a.busy && !strike || away(a, b.x, b.y) > T * (strike ? 0.6 : 0.35) + b.r || Math.hypot(b.vx, b.vy) > Math.max(v * 1.6, a.limits.walk) + T * 0.5 || nearer(others || [], a, b)) return false;
      if (strike) { b.vx = a.vx + (a.x + a.dir.x * T * 0.3 - b.x) * 8; b.vy = a.vy + (a.y + a.dir.y * T * 0.3 - b.y) * 8; return true; }
      if (v < SLOW) return false;
      b.vx = a.dir.x * v * 1.25; b.vy = a.dir.y * v * 1.25; var side = (b.x - a.x) * -a.dir.y + (b.y - a.y) * a.dir.x; b.vx += a.dir.y * side * 6; b.vy -= a.dir.x * side * 6; return true; }          // and back in front of him when it lies to one side
    // his place in the shape is where he stood when he was first seen, also when he comes back after the person played him
    function enlist(list) { men = list.map(function (a) { player(a); var m = homes.filter(function (n) { return n.a === a; })[0]; if (!m) homes.push(m = { a: a, x: a.x, y: a.y, rest: 0, aim: null, shot: false }); if (!m.mood) mood(m); return m; }); }
    // no two attacks are the same: where he stands, how near he goes before he shoots, how he reads a shot; from the play's own random stream
    function mood(m) { m.mood = 1 + g.rand() * 1.5; m.dx = (g.rand() - 0.5) * 0.16 * P.w; m.dy = (g.rand() - 0.5) * 0.3 * P.h; m.bold = 0.7 + 0.6 * g.rand(); m.side = (g.rand() - 0.5) * 0.8; m.read = g.rand() * 2 - 1; }
    // the start and every goal: everybody back to his place, the ball in the middle; ours: this side kicks off, the other one waits a moment
    function kickoff(list, b, first) { enlist(list); if (typeof first !== 'boolean') no('kickoff(players, ball, true when this side kicks off)'); chaser = null; duel = 0; b.held = null; b.x = midX; b.y = midY; b.vx = b.vy = 0; men.forEach(function (m, i) { m.a.place(m.x, m.y, C.dir); m.aim = null; m.rest = first || !i ? 0 : KICKOFF; }); }
    function step(dt, list, b, rivals, person) {
      if (typeof dt !== 'number' || !(dt >= 0) || !Array.isArray(list) || !Array.isArray(rivals)) no('step(dt, players, ball, rivals, person): players and rivals are lists of actors');
      if (!b || !(b.r > 0) || ['x', 'y', 'vx', 'vy'].some(function (n) { return typeof b[n] !== 'number' || b[n] !== b[n]; })) no('step: the ball has x, y, vx, vy and r');
      enlist(list); rivals.forEach(player); if (person) player(person); men.forEach(function (m) { m.rest = Math.max(0, m.rest - dt); if ((m.mood -= dt) <= 0) mood(m); });
      var keeper = men[0], field = men.slice(1).filter(function (m) { return !m.a.down && m.rest <= 0; }), soonX = b.x + b.vx * 0.25, soonY = b.y + b.vy * 0.25;
      function near(m) { return away(m.a, soonX, soonY); }
      if (b.held && homes.some(function (n) { return n.a === b.held; }) && !(keeper && b.held === keeper.a && keeper.aim && keeper.a.state === 'strike')) b.held = null;          // he was knocked down or replaced, or his kick is over
      var best = field.slice().sort(function (p, q) { return near(p) - near(q); })[0] || null;
      if (field.indexOf(chaser) < 0 || best && near(best) < near(chaser) * 0.8) chaser = best;          // not two who take turns at being the nearest
      var held = rivals.filter(function (r) { return !r.down && away(r, b.x, b.y) < r.limits.tall * 0.6 + b.r; }).sort(function (p, q) { return away(p, b.x, b.y) - away(q, b.x, b.y); })[0], all = person ? rivals.concat(person) : rivals;
      var his = person && !person.down && !(held && away(held, b.x, b.y) < away(person, b.x, b.y)) && (!chaser || away(person, soonX, soonY) <= near(chaser) * 1.3);          // the person's ball: his mates run with him, they do not take it from him; one that a rival has they win back together
      // beside the man with the ball long enough, one of the men or the person: it is theirs. Without it nobody could ever take it from one who runs as fast
      var w = [chaser && chaser.a, person].filter(function (a) { return a && !a.busy && away(a, b.x, b.y) < a.limits.tall * 0.75 + b.r; }).sort(function (p, q) { return away(p, b.x, b.y) - away(q, b.x, b.y); })[0];
      duel = held && held.state !== 'strike' && w && away(held, b.x, b.y) < away(w, b.x, b.y) ? duel + dt : 0;          // nobody wins a ball that is his already
      if (duel > 0 && duel >= C.tackle) { duel = 0; var mine = w === person, wx = mine ? w.dir.x : C.dir; b.x = w.x + wx * w.limits.tall * 0.3; b.y = w.y + (mine ? w.dir.y * w.limits.tall * 0.3 : 0); b.vx = wx * P.w * 0.22; b.vy = mine ? w.dir.y * P.w * 0.22 : (w.y <= held.y ? -1 : 1) * P.w * 0.12; }
      men.forEach(function (m) {
        var a = m.a, T = a.limits.tall; if (m.aim && a.state === 'strike') touch(a, b, b.held === a ? [] : all); if (a.busy) return;
        if (m === keeper) { keep(dt, m, b, rivals, person); return; }
        if (m !== chaser || his) {          // his place, carried with the play
          var x = m.x + m.dx + (b.x - midX) * 0.5, y = m.y + m.dy + (b.y - midY) * 0.3; to(a, Math.max(P.x + T, Math.min(P.x + P.w - T, x)), Math.max(P.y + T / 2, Math.min(P.y + P.h - T / 2, y)), T * 0.4, false); return; }
        var gx = theirs - b.x, gy = midY + m.side * Math.min(P.h * 0.5, Math.abs(gx) * 0.8) - b.y, gd = Math.hypot(gx, gy) || 1; gx /= gd; gy /= gd;
        var ahead = (b.x - a.x) * gx + (b.y - a.y) * gy, off = away(a, b.x, b.y);
        if (ahead < -T * 0.1) { var beside = (a.x - b.x) * -gy + (a.y - b.y) * gx, way = beside < 0 ? -1 : 1, back = Math.abs(beside) < T * 0.5 ? 0 : 0.7; to(a, soonX - gx * T * back - gy * way * T * 0.65, soonY - gy * T * back + gx * way * T * 0.65, 1, true); return; }          // he is on the wrong side of it: round it, never through it towards his own goal
        if (off < T * 0.35 + b.r) {
          var pressed = rivals.some(function (r) { return !r.down && away(r, a.x, a.y) < T * 1.1 && (r.x - a.x) * C.dir > -T * 0.2; }), shot = Math.hypot(theirs - b.x, midY - b.y) < P.w * C.shoot * m.bold, mate = !shot && pressed && pass(m, rivals, person);
          if ((shot || mate) && !nearer(all, a, b)) { a.go(gx, gy); if (a.act('kick', { windup: C.windup, moving: 1 })) { m.shot = shot; m.aim = shot ? { x: theirs, y: midY + (g.rand() < 0.5 ? -1 : 1) * C.goal * 0.36 + (g.rand() * 2 - 1) * C.miss * C.goal / 2 } : mate; } return; }
          a.go(gx, gy, true); if (a.dir.x * gx + a.dir.y * gy > 0.5) touch(a, b, all); return; }          // not before he has turned
        to(a, soonX - gx * T * 0.2, soonY - gy * T * 0.2, 1, true); }); }
    // the keeper: between the ball and the goal. What reaches his body stops there; what lies near him he kicks away, to a mate or to the emptier side
    function keep(dt, m, b, rivals, person) {
      var a = m.a, T = a.limits.tall, line = ours + C.dir * T * 0.5, v = Math.hypot(b.vx, b.vy);
      if (away(a, b.x, b.y) < T * 0.3 + b.r + v / 120) { if (v > 1) { b.vx = b.vy = 0; b.x = a.x + C.dir * T * 0.3; b.y = a.y; } a.lookAt(a.x + C.dir * T); }
      if (away(a, b.x, b.y) < T * 0.6 && v < T * 4) { a.lookAt(a.x + C.dir * T); if (a.act('kick', { windup: C.windup })) { b.held = a; b.vx = b.vy = 0; m.shot = false; m.aim = pass(m, rivals, person) || [-1, 1].map(function (s) { return { x: midX, y: midY + s * P.h * 0.38 }; }).sort(function (p, q) { return room(q) - room(p); })[0]; } return; }
      function room(p) { return rivals.reduce(function (n, r) { return Math.min(n, away(r, p.x, p.y)); }, Infinity); }
      var coming = b.vx * C.dir < -P.w * 0.3; m.saw = coming ? (m.saw || 0) + dt : 0; if (coming && m.saw < 0.3 * (1 - C.keeper) + 0.08) return;          // a shot: a moment until he moves, and not always to the right place
      var when = coming ? (line - b.x) / b.vx : 0, y = coming && when > 0 && when < 1.2 ? b.y + b.vy * when + (b.y + b.vy * when - a.y) * m.read * (1 - C.keeper) : midY + (b.y - midY) * Math.min(1, C.goal / P.h * 1.5), half = C.goal / 2;
      y = Math.max(midY - half, Math.min(midY + half, y)); to(a, line, y, T * 0.08, coming || away(a, line, y) > T * (a.state === 'run' ? 0.5 : 1)); }          // he runs for a shot and for a long way; else he walks along his line
    // the mate who is further on, with nobody between; the person too
    function pass(m, rivals, person) {
      var a = m.a, T = a.limits.tall, open = men.slice(1).map(function (n) { return n.a; }).concat(person || []).filter(function (n) { var d = away(a, n.x, n.y); if (n === a || n.down || (n.x - a.x) * C.dir < T * 0.5 || d > P.w * 0.45) return false;
        return !rivals.some(function (r) { var k = Math.max(0, Math.min(1, ((r.x - a.x) * (n.x - a.x) + (r.y - a.y) * (n.y - a.y)) / (d * d))); return k > 0.15 && Math.hypot(a.x + (n.x - a.x) * k - r.x, a.y + (n.y - a.y) * k - r.y) < T * 0.6; }); });
      open.sort(function (p, q) { return (q.x - p.x) * C.dir; }); return open.length ? { x: open[0].x + C.dir * T * 0.5, y: open[0].y } : null; }
    // on the step of the contact: the ball leaves the foot to where he meant it; the person's own player kicks the way he runs. false: he did not reach it
    function kick(a, b) {
      player(a); var m = men.filter(function (n) { return n.a === a; })[0], aim = m && m.aim; if (m) { m.rest = C.rest; m.aim = null; } if (b.held && b.held !== a) return false; b.held = null; if (m && !aim || !a.hits(b)) return false;
      var d = aim ? away(b, aim.x, aim.y) || 1 : 1, v = !aim || m.shot ? P.w * C.power : Math.min(P.w * C.power, d * DRAG + P.w * 0.16); b.vx = (aim ? (aim.x - b.x) / d : a.dir.x) * v; b.vy = (aim ? (aim.y - b.y) / d : a.dir.y) * v; return true; }
    // the ball on the grass: it slows down, and comes back from the side lines; from the goal lines too, except between the posts: then the answer is 1 (the right goal) or -1
    function roll(dt, b) {
      var k = Math.max(0, 1 - DRAG * dt), x = b.x; b.vx *= k; b.vy *= k; b.x += b.vx * dt; b.y += b.vy * dt; b.rot = (b.rot || 0) + Math.hypot(b.vx, b.vy) * dt / b.r * (b.vx < 0 ? -1 : 1);
      if (b.y - b.r < P.y) { b.y = P.y + b.r; b.vy = Math.abs(b.vy) * 0.6; } if (b.y + b.r > P.y + P.h) { b.y = P.y + P.h - b.r; b.vy = -Math.abs(b.vy) * 0.6; }
      var half = C.goal / 2 - b.r, over = x < P.x || x > P.x + P.w; if (over) { b.y = Math.max(midY - half, Math.min(midY + half, b.y)); if (Math.abs(b.vy) > Math.abs(b.vx)) b.vy = 0; }          // who is in the goal stays in it
      if (Math.abs(b.y - midY) <= half) return b.x - b.r > P.x + P.w ? 1 : b.x + b.r < P.x ? -1 : 0;
      if (b.x - b.r < P.x) { b.x = P.x + b.r; b.vx = Math.abs(b.vx) * 0.6; } if (b.x + b.r > P.x + P.w) { b.x = P.x + P.w - b.r; b.vx = -Math.abs(b.vx) * 0.6; } return 0; }
    return { step: step, kick: kick, touch: touch, roll: roll, kickoff: kickoff, limits: C }; }
  window.StudioPhysics.team = team;
  // The camera with limits (2026-12-25): g.camFollow(who, y, smoothing, world). It never shows what is beyond the world; a world smaller than the screen stands in the middle. who: an x, or a list of those who
  // must be seen, the player first: the camera takes the middle of them, and when they are too far apart for one screen it is the player who stays in sight. A play begins with the camera in its place, it does not
  // glide there, and it does not glide across the world to a player who was put elsewhere. The game says where its world ends; nothing is guessed. Tests: tests/test_game_camera.py.
  var SIGHT = 0.12;          // the player is never nearer to the edge of the screen than this share of it, unless the world ends there
  function camera(g, who, y, k, world) {
    function no(m) { throw new Error('g.camFollow: ' + m); }
    function num(v, name) { if (typeof v !== 'number' || v !== v) no(name + ' must be a number'); return v; }
    var w = Object.assign({ left: -Infinity, right: Infinity, top: 0, bottom: 0 }, world || {}), z = g.cam.zoom, W = g.W / z, H = g.H / z, list = Array.isArray(who) ? who : typeof who === 'object' && who ? [who] : null;
    Object.keys(w).forEach(function (n) { if (['left', 'right', 'top', 'bottom'].indexOf(n) < 0) no('unknown limit ' + n + '; limits: left, right, top, bottom'); num(w[n], n); });
    var flat = !world || world.top === undefined && world.bottom === undefined; if (!world || world.bottom === undefined) w.bottom = Math.max(g.H, w.top + g.H); if (w.left >= w.right || w.top >= w.bottom) no('left must be before right, and top above bottom');
    if (list && !list[0]) no('the list of those who must be seen begins with the player'); if (list) list = list.filter(Boolean); if (list) list.forEach(function (a) { num(a.x, 'who.x'); num(a.y, 'who.y'); });
    var share = k === undefined ? 0.12 : num(k, 'smoothing'); if (share < 0 || share > 1) no('smoothing is 0 to 1');
    // in its place at once: the first step it follows (also after a choosing screen), and when the player was put somewhere else; else it glides
    var fresh = g.steps <= 1 || g.camAt === undefined || g.steps < g.camAt || g.steps > g.camAt + 30; g.camAt = g.steps;
    function mid(n) { var v = list.map(function (a) { return a[n]; }); return (Math.min.apply(null, v) + Math.max.apply(null, v)) / 2; }
    function axis(at, first, size, from, to, now) {
      if (to - from <= size) return (from + to - size) / 2;
      var goal = Math.max(from, Math.min(to - size, Math.max(first - size * (1 - SIGHT), Math.min(first - size * SIGHT, at - size / 2)))), s = fresh || first < now || first > now + size ? 1 : share;
      now += (goal - now) * s; now = Math.max(first - size * (1 - SIGHT / 2), Math.min(first - size * SIGHT / 2, now)); return Math.max(from, Math.min(to - size, now)); }
    var x = list ? mid('x') : num(who, 'x'), v = list ? mid('y') : flat ? g.H : num(y, 'y');          // only sideways: the ground, at the foot of the screen, stays in sight also when the camera is near
    g.cam.x = axis(x, list ? list[0].x : x, W, w.left, w.right, g.cam.x); g.cam.y = axis(v, list ? list[0].y : v, H, w.top, w.bottom, g.cam.y); }
  window.StudioPhysics.camera = camera;
  // Who moves the characters (2026-12-25): every g.drawSprite of a role is compared with where that role was drawn a moment before. A figure that covers ground is counted as moved by an actor or by the
  // game's own code, and there also when it was drawn standing (it slides). It only counts: the probe reads it (__studio.movers) and says it as information. Tests: tests/test_game_kit_check.py.
  var MOVES = [20, 1600], WATCHED = 40;      // units a second: slower is a breath or a shake, faster is a new place; at most this many figures of one role
  function watch(g) {
    var seen = Object.create(null), draw = g.drawSprite;          // a role may be called anything, `constructor` too
    g.drawSprite = function (c, role, x, y) {
      var word = String(role).split('@'), pose = /^(.+)-(walk-a|walk-b|jump|action)$/.exec(word[0]), base = pose ? pose[1] : word[0], stands = !pose && (!word[1] || word[1] === 'idle');
      if (g.status === 'playing' && isFinite(x + y)) {
        var r = seen[base] = seen[base] || { actor: 0, game: 0, slides: 0, at: g.steps, now: [], was: [], wasAt: -1 };
        if (g.steps < r.at) { r.now = []; r.was = []; r.wasAt = -1; r.at = g.steps; }
        if (g.steps > r.at) { r.was = r.now; r.wasAt = r.at; r.now = []; r.at = g.steps; }
        if (r.now.length < WATCHED) r.now.push([x, y]);
        if (r.was.length) {
          var near = Math.min.apply(null, r.was.map(function (p) { return Math.hypot(p[0] - x, p[1] - y); })), speed = near * 60 / (r.at - r.wasAt);
          if (speed >= MOVES[0] && speed <= MOVES[1]) { r[g.actorDraws ? 'actor' : 'game'] += 1; if (!g.actorDraws && stands) r.slides += 1; } } }
      return draw.apply(g, arguments); };
    return function () { var out = {}; Object.keys(seen).forEach(function (k) { out[k] = { actor: seen[k].actor, game: seen[k].game, slides: seen[k].slides }; }); return out; }; }
  window.StudioPhysics.watch = watch;
  // ---- the opponents the game plays (2026-12-25): each a Studio.actor. They come near, stand off out of reach, strike one after the other and step back; those who wait stand apart, unless a wall leaves them no room. It only decides:
  // the actor moves and strikes, and the game asks foe.hits(target) on ev.contact as it does for the player. Its chance is g.rand, so a play can be played again. Seen from the side only.
  // The numbers are choices, not measured on real players. Tests: tests/test_game_foes.py. Mutations: tests/negative_controls/game_foes.json.
  var FOES = { turns: 1, windup: 0.45, rest: 0.7, back: 0.55, hold: 1.1, guard: 0.25, answer: 3 }, FLINCH = 0.15, APART = 900, GIVE_UP = 3, SPACE = 0.45, SLACK = 0.12;
  function foes(g, o) {
    function no(m) { throw new Error('Studio.foes: ' + m); }
    if (!g || typeof g.rand !== 'function') no('call Studio.foes(g, {turns, windup, rest, back, hold, guard, answer, words})');
    o = o || {}; Object.keys(o).forEach(function (k) { if (k !== 'words' && !Object.prototype.hasOwnProperty.call(FOES, k)) no('unknown option ' + k + '; options: words, ' + Object.keys(FOES).join(', ')); });
    var C = Object.assign({ words: ['punch', 'kick'] }, FOES, o), minds = [], rest = C.rest, watched = null;
    Object.keys(FOES).forEach(function (k) { if (typeof C[k] !== 'number' || !(C[k] >= 0) || C[k] === Infinity) no(k + ' must be a number from 0'); });
    if (C.turns < 1 || C.turns % 1) no('turns must be a whole number from 1'); if (!Array.isArray(C.words) || !C.words.length) no('words must be a list of strikes');
    C.words.forEach(function (w) { if (typeof w !== 'string' || !w || NOT_A_STRIKE.indexOf(w) >= 0) no('words: ' + w + ' is not a strike'); });
    function anyWord() { return C.words[Math.floor(g.rand() * C.words.length)]; }
    // nobody stands inside the one he fights: the opponent gives way, and at the edge of his place or in his own strike the other one is stopped. In a jump he goes over
    function apart(a, target, most) {
      var room = BODY * (a.limits.tall + target.limits.tall), far = Math.abs(a.x - target.x), away = a.x === target.x ? -a.face : a.x > target.x ? 1 : -1, L = a.limits, T = target.limits, x = a.x, firm = a.state === 'strike';
      if (a.down || target.down || far >= room + 1 || Math.abs(a.lift - target.lift) > room) return;
      if (firm || (away > 0 ? a.x >= L.right : a.x <= L.left)) target.wall = away; if (far >= room) return;
      if (!firm) { a.x = away > 0 ? Math.max(a.x, Math.min(L.right, target.x + room, a.x + most)) : Math.min(a.x, Math.max(L.left, target.x - room, a.x - most)); far += Math.abs(a.x - x); }          // a little in each step: nobody jumps aside in one picture
      if (far < room - 1e-6 && (firm || (away > 0 ? a.x >= L.right : a.x <= L.left))) target.x = away > 0 ? Math.min(target.x, Math.max(T.left, a.x - room, target.x - most)) : Math.max(target.x, Math.min(T.right, a.x + room, target.x + most)); }
    // once in every update, before each foe.update(dt): list is the array of actors still in the fight, target the actor they fight
    function step(dt, list, target) {
      if (typeof dt !== 'number' || !(dt >= 0) || !Array.isArray(list) || !target || typeof target.body !== 'function') no('step(dt, the array of the opponents, the actor they fight)');
      minds = list.map(function (a) { if (!a || typeof a.hits !== 'function') no('an opponent is a Studio.actor'); return minds.filter(function (m) { return m.a === a; })[0] || { a: a, mode: 'wait', t: 0, waited: 0, word: null, guards: false, blows: a.blows, felt: a.blows, since: 0 }; });
      list.forEach(function (a) { apart(a, target, APART * dt); });
      var threat = target.state === 'strike', seen = threat && target.strikes !== watched; if (threat) watched = target.strikes;          // each of his strikes is another chance to guard, also when he chains them
      minds.forEach(function (m) {
        var a = m.a; m.t += dt; m.since = a.blows === m.felt ? m.since + dt : 0; m.felt = a.blows;
        if (a.busy && a.state !== 'strike') { if (m.mode !== 'back') { if (m.mode !== 'wait') rest = C.rest; m.mode = 'back'; } m.t = 0; }          // hit or on the ground: his turn is over, and he steps back when he can
        else if (m.mode === 'strike' && !a.busy) { m.mode = 'back'; m.t = 0; m.blows = a.blows; rest = C.rest * (0.75 + 0.5 * g.rand()); }
        else if (m.mode === 'back' && m.t >= C.back) { m.mode = 'wait'; m.t = m.waited = 0; }
        else if (m.mode === 'come' && (m.t >= GIVE_UP || target.down)) { m.mode = 'wait'; m.t = m.waited = 0; m.blows = a.blows; }          // he cannot get there: the next one's turn
        if (m.mode === 'wait') m.waited += dt; if (seen) m.guards = g.rand() < C.guard; });
      rest = Math.max(0, rest - dt);
      function sideOf(m) { return m.a.x >= target.x ? 1 : -1; }
      var active = minds.filter(function (m) { return m.mode === 'come' || m.mode === 'strike'; }), busy = active.length, taken = active.map(sideOf);
      if (!rest && busy < C.turns && !target.down) {      // the turn goes to the one who waited longest; two at once come from his two sides, never one inside the other
        var next = null; minds.forEach(function (m) { if (m.mode === 'wait' && !m.a.busy && taken.indexOf(sideOf(m)) < 0 && (!next || m.waited > next.waited + 1e-9)) next = m; });
        if (next) { next.mode = 'come'; next.t = 0; next.word = anyWord(); if (busy + 1 < C.turns) rest = C.rest / 2; } }
      [-1, 1].forEach(function (side) {      // who waits stands in a row on his side, the nearest first
        minds.filter(function (m) { return m.mode === 'wait' && sideOf(m) === side; }).sort(function (p, q) { return Math.abs(p.a.x - target.x) - Math.abs(q.a.x - target.x); }).forEach(function (m, i) { m.row = i; }); });
      function reaches(m) { var a = m.a, L = a.limits; return a.face === (a.x > target.x ? -1 : 1) && a.x >= L.left && a.x <= L.right && !!a.hits(target, { word: m.word }); }      // never from outside his limits, where nobody sees him
      function free(m) { var on = minds.filter(function (n) { return n !== m && (n.mode === 'come' || n.mode === 'strike'); }); return on.length < C.turns && on.map(sideOf).indexOf(sideOf(m)) < 0; }
      minds.forEach(function (m) {
        var a = m.a, way = a.x > target.x ? -1 : 1, far = Math.abs(a.x - target.x), tall = a.limits.tall; a.lookAt(target.x);
        // hit again and again he would never have his turn, and a player who only walks on and presses would win untouched: after so many blows he strikes through the next one
        if (C.answer && a.blows - m.blows >= C.answer && m.since >= FLINCH && m.mode !== 'strike' && !a.down && !target.down && free(m)) {
          m.word = m.mode === 'come' && m.word || anyWord();
          if (reaches(m)) { a.act(m.word, { windup: C.windup, firm: true }); m.mode = 'strike'; m.blows = a.blows; return; }
          if (!a.busy && m.mode !== 'come') { m.mode = 'come'; m.t = 0; } }
        if (a.busy) return;
        var guard = threat && m.guards && far < tall && g.motionInfo(a.role, 'block'); if (guard && guard.own) { a.hold('block'); return; }          // a role whose pictures have no guard would only stand still
        if (m.mode === 'back') { a.go(-way); return; }
        if (m.mode === 'come') { if (reaches(m)) { a.act(m.word, { windup: C.windup }); m.mode = 'strike'; } else a.go(way); return; }
        var stand = (C.hold + SPACE * m.row) * tall; if (far > stand + SLACK * tall) a.go(way); else if (far < stand - SLACK * tall) a.go(-way, 0); }); }
    return { step: step }; }
  window.StudioPhysics.foes = foes;
})();
