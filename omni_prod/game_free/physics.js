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
  var STRIKE_MOST = 0.5, SPECIAL_MOST = 0.8;
  var BUFFER = 0.2, CHAIN = 0.1, STILL = 0.08, STUN = 0.45, FALL_MAX = 1.6, LIE = 0.6, RISE = 1.2, PUSH = 300, PUSH_FRICTION = 1200, SLOW = 12, JUMP_CUT = 40, DEAD = 0.1, TRACKS = 8, made = 0;
  // what a word plays: the first of these the character has a motion for (its video was refused, or its kind never had one)
  var PLAYS = { idle: ['idle'], walk: ['walk', 'run'], run: ['run', 'walk'], jump: ['jump'], block: ['block'], crouch: ['crouch'], win: ['win'], hit: ['hit'], fall: ['fall', 'hit'], 'get-up': ['get-up'],
                punch: ['strike-a', 'attack', 'strike-b'], kick: ['strike-b', 'strike-a', 'attack'], 'strike-a': ['strike-a', 'attack', 'strike-b'], 'strike-b': ['strike-b', 'strike-a', 'attack'],
                attack: ['attack', 'strike-a', 'strike-b'], action: ['strike-a', 'attack', 'strike-b'], special: ['special', 'strike-a', 'attack'], 'throw': ['strike-b', 'strike-a', 'attack'] };
  var SPORT_KICK = ['strike-a', 'strike-b', 'attack'];      // in a ball game Google is asked for a kick as strike-a and for a throw as strike-b (game_motion.SPORT_STRIKES): the option sport
  var OTHER_STRIKE = { punch: 'strike-b', 'strike-a': 'strike-b', action: 'strike-b', kick: 'strike-a', 'strike-b': 'strike-a', special: 'strike-a', 'throw': 'strike-a', attack: 'strike-b', 'sport-kick': 'strike-b' };
  var NOT_A_STRIKE = ['idle', 'walk', 'run', 'jump', 'block', 'crouch', 'win', 'hit', 'fall', 'get-up'], HELD = ['block', 'crouch', 'win'];
  // where a body is and what a strike covers, in shares of the character's height (`tall`): [how far in front of his feet, from this high, to this high]. Choices, not measured on Google's pictures
  // JUMP: how high he jumps, so that at the top he is over a kick (0.7) and a punch (0.88)
  var BODY = 0.15, LOW = 0.54, JUMP = 0.95, REACH = { punch: [0.5, 0.55, 0.88], 'strike-a': [0.5, 0.55, 0.88], action: [0.5, 0.55, 0.88], 'throw': [0.5, 0.55, 0.88], kick: [0.6, 0, 0.7], 'strike-b': [0.6, 0, 0.7], attack: [0.6, 0.2, 0.9], special: [0.75, 0.1, 0.95] };
  function actor(g, role, o) {
    function no(m) { throw new Error('Studio.actor: ' + m); }
    function number(v, name, least) { if (typeof v !== 'number' || v !== v || v < least) no(name + ' must be a number' + (least === 0 ? ' from 0' : '')); return v; }
    function options(p, names, where) { Object.keys(p).forEach(function (k) { if (names.indexOf(k) < 0) no(where + ': unknown option ' + k + '; options: ' + names.join(', ')); }); }
    if (!g || typeof g.poseRole !== 'function' || typeof role !== 'string' || !role) no('call Studio.actor(g, "the role of a sprite", {x, y})');
    options(o || {}, ['x', 'y', 'face', 'id', 'sport', 'above', 'heavy'].concat(Object.keys(ACTOR)), 'Studio.actor');
    var C = Object.assign({}, ACTOR, o || {}); ['x', 'y'].concat(Object.keys(ACTOR)).forEach(function (k) { number(C[k], k, ['x', 'y', 'left', 'right', 'top', 'bottom'].indexOf(k) < 0 ? 0 : -Infinity); });
    if (C.tall && (!o || o.jump === undefined)) C.jump = Math.sqrt(2 * C.gravity * JUMP * C.tall);
    if (C.left > C.right || C.top > C.bottom) no('left must not be beyond right, nor top beyond bottom');
    var a = { role: role, limits: C, strikes: 0, blows: 0, wall: 0 }, name = (C.id === undefined ? 'actor-' + (made += 1) : C.id), ends = 0, rise, act, want, held, gait, still, goX, goY, fast, went, looked, pushX, lastX, lastY, airSince;

    // a new round, a respawn: standing at (x, y), nothing begun, nothing kept
    a.place = function (x, y, face) {
      a.x = number(x, 'x', -Infinity); a.y = number(y, 'y', -Infinity); a.vx = a.vy = a.lift = rise = 0; if (face !== undefined && face !== 1 && face !== -1) no('face is 1 or -1');
      a.face = face || a.face || 1; a.dir = { x: a.face, y: 0 }; a.state = gait = 'idle'; a.busy = a.down = a.air = a.out = false; act = want = held = airSince = null; still = STILL; pushX = goX = goY = 0; fast = went = looked = false; lastX = a.x; lastY = a.y; ends = (ends + 1) % TRACKS; };          // another track of the kit's: a strike he was in is not played on
    a.place(C.x, C.y, C.face);

    // the motion a word plays on this character: { state, own, seconds, hitAt }. Without one he is shown standing, or in the still pose of a game that has no videos (`pose`)
    function find(word, pose) {
      var names = word === 'kick' && C.sport ? SPORT_KICK : PLAYS[word] || [word], m, stands = false;
      if (g.ownMotions) {      // OMNI_GAME_BUTTONS: a strike is never shown as the OTHER strike (a kick that punched); without its own video the standing picture stays
        var other = OTHER_STRIKE[word === 'kick' && C.sport ? 'sport-kick' : word]; if (other) { var punches = other === 'strike-a' && g.motionInfo(role, 'strike-a'), has = !!punches && punches.own;          // the kit shows "attack" with the video of the punch
          names = names.filter(function (n) { return n !== other && !(has && n === 'attack'); }); stands = has; } }
      for (var i = 0; i < names.length; i++) { m = g.motionInfo(role, names[i]); if (m && m.own) return { state: names[i], own: true, seconds: m.seconds, hitAt: m.hitAt }; }
      return { state: stands || g.motionInfo(role, 'idle') ? 'idle' : pose || 'idle', own: false, seconds: 0, hitAt: null }; }
    a.shows = function (word) { return find(word).own; };          // is there a video of its own for this word
    // window.__art.planned: the roles whose videos follow a motion plan (game_motion_plan). Only for them does a missing video mean "this motion does not exist"
    a.planned = function () { return ((window.__art || {}).planned || []).indexOf(role) >= 0; };
    function known(word) { if (typeof word !== 'string') no('a motion is named by a word'); if (!Object.prototype.hasOwnProperty.call(PLAYS, word)) g.poseRole(role, word, 0); }      // a move of the role's own; a word the kit does not know is its error, at once
    // lead(motion): how far into the motion it is shown from. The millionth keeps a frame that starts exactly now from being rounded to the one before it.
    function begin(kind, word, pose, lead) { var m = find(word, pose), l = m.own ? Math.max(0, lead(m)) : 0; act = { kind: kind, word: word, m: m, start: g.time, since: g.time - l - 1e-6, lead: l }; }
    function whole() { return 0; }
    // the player's own strike never holds him longer than this from the press, whatever the game or the clip asks (a clip that bent to the floor after its punch kept the stick dead for over a
    // second). `heavy: true` on the actor is a game that asks for slow heavy strikes. An opponent is never cut: his windup is the warning the player is given.
    function mine() { return !C.heavy && typeof g.isPlayer === 'function' && g.isPlayer(a); }
    function strike(q) {
      var at = q.windup, follow = q.follow;
      if (mine()) { var most = q.word === 'special' || !Object.prototype.hasOwnProperty.call(PLAYS, q.word) ? SPECIAL_MOST : STRIKE_MOST; at = Math.min(at, most - CHAIN); follow = Math.min(follow, most - at); }
      begin('strike', q.word, 'action', whole);
      if (typeof g.noteStrike === 'function' && g.isPlayer(a)) g.noteStrike(C.heavy ? 'heavy' : q.word);
      act.at = at; if (act.m.own && act.m.hitAt !== null) act.since = act.start + at - act.m.hitAt - 1e-6;      // a warning longer than the clip's own: its first frame is held (pose), then it plays
      act.end = act.at + follow; act.moving = q.moving; act.landed = false; act.firm = q.firm; a.strikes += 1; }

    // this way for this step: x, y are -1..1 (input.x, input.y); y is for a pitch or a street seen from above
    a.go = function (x, y, run) { goX = clamp(number(x, 'go x', -Infinity), -1, 1); goY = clamp(number(y === undefined ? 0 : y, 'go y', -Infinity), -1, 1); var n = Math.hypot(goX, goY); if (n < DEAD) goX = goY = 0; if (n > 1) { goX /= n; goY /= n; } fast = !!run; went = true; };
    // a strike, or a move of the role's own. true: it began; false: he is busy, and the press is kept for a moment (on the ground it is not)
    a.act = function (word, p) {
      known(word); if (g.ownMotions) g.noteAct(a, word, find(word)); if (NOT_A_STRIKE.indexOf(word) >= 0) no('act is for a strike or a move of the role, not ' + word); p = p || {}; options(p, ['windup', 'follow', 'moving', 'firm'], 'act'); var q = { word: word, left: BUFFER, firm: !!p.firm };          // firm: it begins also in the middle of a blow taken, and until it lands a blow does not stop it
      ['windup', 'follow', 'moving'].forEach(function (k) { q[k] = number(p[k] === undefined ? C[k] : p[k], k, 0); });
      if (q.firm && act && act.kind === 'hurt') { act = null; pushX = 0; ends = (ends + 1) % TRACKS; }
      if (!act) { strike(q); return true; }
      if (!a.down) want = q; return false; };
    a.hold = function (word) { known(word); if (HELD.indexOf(word) < 0) no('hold takes block, crouch or win, not ' + word); if (g.ownMotions) g.noteAct(a, word, find(word)); if (!held || held.word !== word) held = { word: word, since: g.time - 1e-6 }; held.now = true; };      // kept while it is called in every step: 'block', 'crouch', 'win'
    // a jump: true when it began. The kit takes him up and down: a.lift is how high he is above his feet's place (x, y), which go on being his place on the ground
    a.jump = function (speed) { if (g.ownMotions) g.noteAct(a, 'jump', find('jump')); if (act || held && held.now || a.air || a.lift > 0) return false; rise = number(speed === undefined ? C.jump : speed, 'jump', 0); a.lift = rise > 0 ? 1e-6 : 0; return rise > 0; };
    a.lookAt = function (x) { looked = true; if (!act && Math.abs(number(x, 'lookAt', -Infinity) - a.x) > 1) a.face = x > a.x ? 1 : -1; };          // never turns in the middle of a strike, a blow or a fall
    // a blow taken. false: he is on the ground or getting up, and nothing happened
    a.hurt = function (p) {
      p = p || {}; options(p, ['dir', 'push', 'stun', 'down', 'out'], 'hurt'); if (p.dir !== undefined && p.dir !== 1 && p.dir !== -1) no('hurt: dir is 1 or -1');
      var push = number(p.push === undefined ? PUSH : p.push, 'push', 0), stun = number(p.stun === undefined ? STUN : p.stun, 'stun', 0);
      if (!a.down) a.blows += 1; if (act && act.firm && !act.landed && !p.down && !p.out) return true;          // a firm strike goes on: he takes the blow and is not stopped
      if (a.down) return false;
      want = null; a.vx = a.vy = 0; pushX = (p.dir || -a.face) * push; a.down = !!(p.down || p.out); a.out = !!p.out;
      // planned with a fall video and no get-up video: a knockdown would pop him up from the ground, so he takes it standing. `out` still falls
      if (a.down && !p.out && a.planned() && find('fall').own && !find('get-up').own) a.down = false;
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
    // the games-quality plan of 2026-12-30, 5ג (the owner 2026-12-31: one action in the engine, only on a hit): what a blow does, all of it in ONE step, the step of ev.contact, and nothing of it
    // when it misses. land(target, options) asks hits; on a miss it returns null and plays, shows and moves nothing. On a hit, in this same step: the sound, the sparks at the place they meet,
    // the stop and the shake, and either target.hurt (an actor; returns {x, y, blocked, landed}, landed false when he was already down: then nothing happens, not even the sound) or the ball's
    // new speed (a ball {x, y, r, vx, vy}). A guarded blow: the guard's sound and a small burst, no hurt. The game takes health off only when landed is true. Asked at any other step: an error.
    // options: word, reach, low, high (as hits); push 300, stun, down, out (as hurt); speed 600, lift 200 (a ball); sound 'hit' (a ball: 'kick'; false: none); burst {} of g.burst; hitstop 70 (ms); shake 0.2.
    a.land = function (target, p) {
      p = p || {}; options(p, ['word', 'reach', 'low', 'high', 'push', 'stun', 'down', 'out', 'speed', 'lift', 'sound', 'burst', 'hitstop', 'shake'], 'land');
      if (landsAt !== g.time || !landWord) no('land is asked on the step of ev.contact, after update: never at the press, never later');
      // every option is checked before anything happens: a wrong one never leaves half a blow behind
      var MOST = { push: 3000, stun: 5, speed: 5000, lift: 5000, hitstop: 500, shake: 2 };          // a blow never freezes or flings a game for good: hitstop Infinity would stop it forever (review of #1088)
      Object.keys(MOST).forEach(function (k) { if (p[k] !== undefined && Math.abs(number(p[k], 'land ' + k, k === 'lift' ? -MOST.lift : 0)) > MOST[k]) no('land ' + k + ' is at most ' + MOST[k]); });          // lift below 0 sends the ball down: a spike, a header (review of #1088)
      if (p.sound !== undefined && p.sound !== false && typeof p.sound !== 'string') no('land: sound is the name of a sound, or false');
      if (typeof p.sound === 'string' && g.sound && typeof g.sound.names === 'function' && g.sound.names().indexOf(p.sound) < 0) no('land: no sound named ' + p.sound + '; names: ' + g.sound.names().join(', ') + ' (g.sound.tone is for your own, after land with sound: false)');          // known before the blow, never after it landed
      if (p.burst !== undefined && (!p.burst || typeof p.burst !== 'object')) no('land: burst is the options of g.burst');
      if (landedOn.indexOf(target) >= 0) no('land: this blow already landed on this target in this step');
      var q = { word: p.word || landWord }; ['reach', 'low', 'high'].forEach(function (k) { if (p[k] !== undefined) q[k] = p[k]; });
      var r = a.hits(target, q); if (!r) return null;
      landedOn.push(target);
      var ball = target && typeof target.body !== 'function' && target.r !== undefined, landed = true;
      if (r.blocked) landed = false;
      else if (ball) { var sp = p.speed === undefined ? 600 : p.speed, up = p.lift === undefined ? 200 : p.lift;
        if (C.above) { target.vx = a.dir.x * sp; target.vy = a.dir.y * sp; } else { target.vx = a.face * sp; target.vy = -up; } }
      else if (typeof target.hurt === 'function') landed = target.hurt({ dir: a.face, push: p.push === undefined ? PUSH : p.push, stun: p.stun, down: !!p.down, out: !!p.out }) !== false;
      if (!r.blocked && !landed) return { x: r.x, y: r.y, blocked: false, landed: false };          // a target of the game's own whose hurt said no: nothing is heard or seen
      var snd = p.sound === undefined ? (r.blocked ? 'land' : ball ? 'kick' : 'hit') : p.sound;
      if (snd) g.sound.play(snd);
      g.burst(r.x, r.y, Object.assign(r.blocked ? { n: 6, speed: 120 } : { n: 14 }, p.burst || {}));
      if (!r.blocked) { var stop = p.hitstop === undefined ? 70 : p.hitstop; if (stop > 0) g.hitstop(stop); g.shake(p.shake === undefined ? 0.2 : p.shake); }          // g.hitstop(0) would be its default of 60 ms
      return { x: r.x, y: r.y, blocked: r.blocked, landed: landed }; };
    var landsAt = -1, landWord = null, landedOn = [];

    // once in every update, after go, act, hold and lookAt: moves him and says what happened in this step: { began, contact, ended }, each a word or null. contact: the arm or the foot is there NOW
    a.update = function (dt) {
      number(dt, 'update(dt)', 0); var had = !!act, ev = { began: null, contact: null, ended: null }, t = act ? g.time - act.start + 1e-6 : 0;
      if (act && act.kind === 'strike') {
        if (!act.said) { act.said = true; ev.began = act.word; }
        if (!act.landed && t >= act.at) { act.landed = true; ev.contact = act.word; }
        else if (act.landed && (t >= act.end || t >= act.at + CHAIN && (want || (goX || goY) && act.moving < 1 && mine()))) { ev.ended = act.word; act = null; }      // the blow landed: a kept press, or the player's stick, ends the recovery
      } else if (act && t >= act.end) {
        if (act.kind === 'down') { ends = (ends + 1) % TRACKS; begin('up', 'get-up', null, function (m) { return m.seconds - RISE; }); act.end = act.m.own ? act.m.seconds - act.lead : 0.3; }
        else { ev.ended = act.word; act = null; a.down = false; pushX = 0; } }
      if (had && !act && !want) ends = (ends + 1) % TRACKS;      // his strike or blow is over NOW: the next motion is another track of the kit's, which would else play the old clip to its end while he walks
      if (want && !act) { strike(want); act.said = true; ev.began = want.word; want = null; } else if (want && !(act && act.kind === 'strike' && mine()) && (want.left -= dt) <= 0) want = null;      // the player's press during his own strike waits for its end
      if (held && (!held.now || a.air || a.lift > 0)) held = null;          // nobody crouches or guards in the air
      var share = act ? (act.kind === 'strike' ? act.moving : 0) : held ? 0 : 1, top = (fast && C.run ? C.run : C.walk) * share, k = (goX || goY) && share ? C.accel : C.friction;
      if (a.wall && goX * a.wall > 0) goX = 0; a.wall = 0;          // somebody stands there: he does not walk on the spot against him
      var steered = !went && !a.vx && !a.vy, dx = a.x - lastX, dy = a.y - lastY;          // steered: the game moves him itself (a body of Studio.platformer, a team-mate): the ground since the last step
      var keep = typeof g.keepIn === 'function' ? g.keepIn(a) : null, lo = keep ? Math.max(C.left, keep.left) : C.left, hi = keep ? Math.min(C.right, keep.right) : C.right;          // never walked or pushed under the buttons; who is there already may only come in
      if (steered) { if (Math.hypot(dx, dy) > JUMP_CUT) dx = dy = 0; if (airSince !== null) dy = 0; }                      // put somewhere else, not walked there
      else { a.vx = approach(a.vx, goX * top, k * dt); a.vy = approach(a.vy, goY * top, k * dt); dx = a.x; dy = a.y;
        a.x = clamp(a.x + a.vx * dt, Math.min(lo, a.x), Math.max(hi, a.x)); a.y = clamp(a.y + a.vy * dt, Math.min(C.top, a.y), Math.max(C.bottom, a.y)); dx = a.x - dx; dy = a.y - dy; if (!dx) a.vx = 0; if (!dy) a.vy = 0; }      // an edge stops him; who was put beyond it (an opponent who comes in from outside) may only come in
      if (pushX) { a.x = clamp(a.x + pushX * dt, Math.min(lo, a.x), Math.max(hi, a.x)); pushX = approach(pushX, 0, PUSH_FRICTION * dt); }
      lastX = a.x; lastY = a.y; var speed = dt ? Math.hypot(dx, dy) / dt : 0;
      if (a.lift > 0) { a.lift = Math.max(0, a.lift + rise * dt - C.gravity * dt * dt / 2); rise -= C.gravity * dt; }
      if (!act) { var l = Math.hypot(goX, goY); if (looked) a.dir = { x: a.face, y: 0 }; else if (l) a.dir = { x: goX / l, y: goY / l }; else if (steered && speed > SLOW) a.dir = { x: dx / speed / dt, y: dy / speed / dt }; }      // the way he heads: what a kick on a pitch seen from above goes by
      if (!act && !looked && Math.abs(dx) > SLOW * dt) a.face = dx > 0 ? 1 : -1;
      if (speed > SLOW) { still = 0; gait = C.run > C.walk && speed > C.walk + (C.run - C.walk) * (gait === 'run' ? 0.25 : 0.5) ? 'run' : 'walk'; }      // a band between them, so that they do not flicker
      else if ((still += dt) >= STILL) gait = 'idle';
      if (!a.air && !(a.lift > 0)) airSince = null; else if (airSince === null) airSince = g.time - 1e-6;
      a.state = act ? act.kind : held ? held.word : airSince !== null ? 'jump' : gait; a.busy = !!act;
      if (ev.contact) { landsAt = g.time; landWord = ev.contact; landedOn = []; }          // land() is asked on this step only
      if (held) held.now = false; goX = goY = 0; fast = went = looked = false; return ev; };

    // the motion he is in: { state, since } for g.poseRole and g.drawSprite. A motion that goes round has no `since`: its frame is the game clock's
    a.pose = function () {
      if (act) return { state: act.m.state, since: act.m.own ? Math.min(act.since, g.time) : undefined };
      var m = find(held ? held.word : airSince !== null ? 'jump' : gait, held ? null : airSince !== null ? 'jump' : gait === 'idle' ? null : 'walk');
      return { state: m.state, since: !m.own ? undefined : held ? held.since : airSince !== null ? airSince : undefined }; };
    a.draw = function (c, h, p, fallback) {
      var s = a.pose(), q = Object.assign({ face: a.face }, p || {}, { id: name + ':' + ends }); if (s.since !== undefined) q.since = s.since;
      if (!window.__art && typeof fallback !== 'function') no('draw(c, height, options, function (c) { draw him here }): this game has no generated pictures, so without the function nobody is seen');
      return g.drawSprite(c, g.poseRole(role, s.state, g.time), a.x, a.y - a.lift, h, q, fallback); };
    return a; }
  window.StudioPhysics.actor = actor;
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
    function anyWord(a) { var own = a.planned() ? C.words.filter(function (w) { return a.shows(w); }) : []; return own.length ? own[Math.floor(g.rand() * own.length)] : C.words[Math.floor(g.rand() * C.words.length)]; }          // never a strike he has no video of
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
      if (typeof g.noteFight === 'function' && list.some(function (a) { return a && !a.out; })) g.noteFight();
      minds = list.map(function (a) { if (!a || typeof a.hits !== 'function') no('an opponent is a Studio.actor'); a.foe = true; return minds.filter(function (m) { return m.a === a; })[0] || { a: a, mode: 'wait', t: 0, waited: 0, word: null, guards: false, blows: a.blows, felt: a.blows, since: 0 }; });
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
        if (next) { next.mode = 'come'; next.t = 0; next.word = anyWord(next.a); if (busy + 1 < C.turns) rest = C.rest / 2; } }
      [-1, 1].forEach(function (side) {      // who waits stands in a row on his side, the nearest first
        minds.filter(function (m) { return m.mode === 'wait' && sideOf(m) === side; }).sort(function (p, q) { return Math.abs(p.a.x - target.x) - Math.abs(q.a.x - target.x); }).forEach(function (m, i) { m.row = i; }); });
      function reaches(m) { var a = m.a, L = a.limits; return a.face === (a.x > target.x ? -1 : 1) && a.x >= L.left && a.x <= L.right && !!a.hits(target, { word: m.word }); }      // never from outside his limits, where nobody sees him
      function free(m) { var on = minds.filter(function (n) { return n !== m && (n.mode === 'come' || n.mode === 'strike'); }); return on.length < C.turns && on.map(sideOf).indexOf(sideOf(m)) < 0; }
      minds.forEach(function (m) {
        var a = m.a, way = a.x > target.x ? -1 : 1, far = Math.abs(a.x - target.x), tall = a.limits.tall; a.lookAt(target.x);
        // hit again and again he would never have his turn, and a player who only walks on and presses would win untouched: after so many blows he strikes through the next one
        if (C.answer && a.blows - m.blows >= C.answer && m.since >= FLINCH && m.mode !== 'strike' && !a.down && !target.down && free(m)) {
          m.word = m.mode === 'come' && m.word || anyWord(a);
          if (reaches(m)) { a.act(m.word, { windup: C.windup, firm: true }); m.mode = 'strike'; m.blows = a.blows; return; }
          if (!a.busy && m.mode !== 'come') { m.mode = 'come'; m.t = 0; } }
        if (a.busy) return;
        var keep = typeof g.keepIn === 'function' ? g.keepIn(a) : null; if (keep && (a.x < keep.left - 1 || a.x > keep.right + 1)) { a.go(a.x < keep.left ? 1 : -1); return; }          // he came from outside: first into the picture, clear of the buttons
        var guard = threat && m.guards && far < tall && g.motionInfo(a.role, 'block'); if (guard && guard.own) { a.hold('block'); return; }          // a role whose pictures have no guard would only stand still
        if (m.mode === 'back') { a.go(-way); return; }
        if (m.mode === 'come') { if (reaches(m)) { a.act(m.word, { windup: C.windup }); m.mode = 'strike'; } else a.go(way); return; }
        var stand = (C.hold + SPACE * m.row) * tall; if (far > stand + SLACK * tall) a.go(way); else if (far < stand - SLACK * tall) a.go(-way, 0); }); }
    return { step: step }; }
  window.StudioPhysics.foes = foes;
})();
