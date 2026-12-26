// A run-and-jump adventure in the classic mould: coins, bumpable blocks, walking enemies you can stomp, a flag. The hero's head is the customer's photo when there is one.
var TS = 40, ROWS = 15;
Studio.game({
  title: 'סופר גיבור', lang: 'he', seed: 3, lives: 3, theme: { bg: '#78c8ff', text: '#ffffff', accent: '#ffd166' },
  texts: { start: 'רוצו וקפצו! אספו מטבעות, דרכו על האויבים מלמעלה והגיעו לדגל עם הכפתורים במסך. החזיקו קפיצה כדי לקפוץ גבוה.', keys: 'במקלדת: חצים לרוץ, רווח לקפוץ.',
           win: 'הגעתם לדגל! כל הכבוד!', lose: 'נגמרו החיים' },
  controls: { move: 'lr', buttons: [{ name: 'action', label: '⤒', aria: 'קפיצה' }, { name: 'action2', label: '⚡', aria: 'ריצה' }] },
  music: { bpm: 134, root: 52, scale: 'major', energy: 0.8 },
  init: function (g) {
    var s = g.state, rows = [], x, y, COLS = 150, rnd = g.rand;
    for (y = 0; y < ROWS; y++) { rows.push([]); for (x = 0; x < COLS; x++) rows[y].push(y >= 13 ? '#' : '.'); }
    var gaps = [[22, 24], [41, 43], [58, 61], [79, 81], [96, 99]];
    gaps.forEach(function (gp) { for (x = gp[0]; x <= gp[1]; x++) { rows[13][x] = '.'; rows[14][x] = '.'; } });
    function put(x0, y0, str) { for (var i = 0; i < str.length; i++) rows[y0][x0 + i] = str[i]; }
    put(12, 9, 'B?B?B'); put(30, 9, '?BBB?'); put(31, 5, 'BBB'); put(48, 10, 'BBBB'); put(64, 9, 'B?B'); put(66, 5, '?'); put(86, 9, '?B?B?'); put(104, 10, 'BBB');
    for (var st = 0; st < 6; st++) for (var h = 0; h <= st; h++) rows[12 - h][122 + st] = '#';
    s.map = Studio.tiles(rows.map(function (r) { return r.join(''); }), TS); s.coins = []; s.enemies = []; s.pops = []; s.t = 0;
    [[8, 11], [9, 11], [10, 11], [17, 10], [18, 9], [19, 10], [26, 8], [27, 7], [28, 8], [33, 4], [34, 4], [35, 4], [45, 11], [46, 11], [53, 9], [54, 9], [55, 9], [68, 11], [69, 11], [90, 8], [91, 8], [92, 8], [100, 7], [101, 7], [110, 11], [111, 11], [112, 11]].forEach(function (p) { s.coins.push({ x: p[0] * TS + 20, y: p[1] * TS + 20, got: false }); });
    [[16, 12, 1], [36, 12, 1], [52, 12, 1], [70, 12, 1], [88, 12, 1], [106, 12, 1], [112, 12, 1]].forEach(function (e) { s.enemies.push({ x: e[0] * TS, y: e[1] * TS - 4, w: 30, h: 28, vx: -50 - rnd() * 20, vy: 0, alive: true, squash: 0, hue: e[0] % 2 }); });
    s.p = { x: 3 * TS, y: 11 * TS, w: 26, h: 56, vx: 0, vy: 0, face: 1, inv: 0, squash: 0 }; s.flagX = 142 * TS; s.cam = 0; s.coinCount = 0; s.kills = 0;
    g.track(s.p);                                                    // the hero: x and y
  },
  update: function (g, dt, input) {
    g.play = { x: 0, y: 0, w: g.W, h: g.H };                          // the level fills the whole screen
    var s = g.state, p = s.p, map = s.map; s.t += dt; if (p.inv > 0) p.inv -= dt; p.squash *= 0.86;
    var ev = Studio.platformer(p, input, dt, { maxSpeed: 230 }); Studio.stepBody(p, dt, map, ev);
    if (ev.jumped) { p.squash = -0.5; g.sound.play('jump'); g.burst(sx(g, p.x + p.w / 2), sy(g, p.y + p.h), { n: 6, color: '#fff', speed: 80, life: 0.35, gravity: 120, spread: Math.PI, angle: -Math.PI / 2 }); }
    if (ev.landed) { p.squash = 0.6; g.sound.play('land'); g.burst(sx(g, p.x + p.w / 2), sy(g, p.y + p.h), { n: 8, color: ['#e9e1c9', '#cdbf99'], speed: 110, life: 0.4, gravity: 200, spread: Math.PI, angle: -Math.PI / 2 }); }
    if (ev.bumped) { var b = ev.bumped; if (b.ch === '?') { map.set(b.x, b.y, 'X'); g.addScore(100, sx(g, b.x * TS + 20), sy(g, b.y * TS - 10)); g.sound.play('coin'); s.coinCount++; g.burst(sx(g, b.x * TS + 20), sy(g, b.y * TS), { n: 12, color: ['#ffd166', '#fff'], speed: 220, glow: true }); s.pops.push({ x: b.x, y: b.y, t: 0 }); }
      else if (b.ch === 'B') { g.sound.play('hit'); g.shake(0.15); s.pops.push({ x: b.x, y: b.y, t: 0 }); } }
    s.pops.forEach(function (q) { q.t += dt; }); s.pops = s.pops.filter(function (q) { return q.t < 0.25; });
    s.coins.forEach(function (c) { if (!c.got && Math.abs(c.x - (p.x + p.w / 2)) < 26 && Math.abs(c.y - (p.y + p.h / 2)) < 36) { c.got = true; s.coinCount++; g.addScore(50, sx(g, c.x), sy(g, c.y - 14)); g.sound.tone({ type: 'triangle', freq: 880 + (s.coinCount % 8) * 60, dur: 0.12, vol: 0.2 });
      g.burst(sx(g, c.x), sy(g, c.y), { n: 8, color: ['#ffd166', '#fff3a6'], speed: 160, life: 0.45, glow: true }); } });
    s.enemies.forEach(function (e) {
      if (!e.alive) { e.squash += dt; return; }
      e.vy = Math.min(700, e.vy + 1800 * dt); var ox = e.x; Studio.moveBody(e, e.vx * dt, 0, map); if (e.hitWall) e.vx = -e.vx;
      Studio.moveBody(e, 0, e.vy * dt, map); var ahead = e.vx < 0 ? e.x - 2 : e.x + e.w + 2; if (e.onGround && !map.solid(Math.floor(ahead / TS), Math.floor((e.y + e.h + 4) / TS))) e.vx = -e.vx;
      if (Studio.overlap(p, e)) { if (p.vy > 80 && p.y + p.h - e.y < 26) { e.alive = false; p.vy = -420; s.kills++; g.addScore(200 + 50 * Math.min(4, s.kills), sx(g, e.x), sy(g, e.y - 20)); g.sound.play('hit'); g.hitstop(60); g.shake(0.25);
          g.burst(sx(g, e.x + e.w / 2), sy(g, e.y + e.h / 2), { n: 16, color: ['#b583ff', '#fff'], speed: 260 }); } else if (p.inv <= 0) { hurt(g, p); } }
    });
    if (p.y > g.H + 200 || p.y > ROWS * TS + 160) { hurt(g, p); if (g.status === 'playing') { p.x = Math.max(3 * TS, p.x - 6 * TS); p.y = 5 * TS; p.vy = 0; p.vx = 0; } }
    if (p.x + p.w > s.flagX) { g.addScore(1000, sx(g, p.x), sy(g, p.y - 40)); g.burst(sx(g, s.flagX), sy(g, 6 * TS), { n: 80, color: ['#ff5d5d', '#ffd166', '#4da3ff', '#7bd88f'], speed: 420, life: 1.4, shape: 'square', size: 8 }); g.win(); }
    var target = p.x + p.w / 2 + p.face * 60; s.cam = g.lerp(s.cam, g.clamp(target - g.W * 0.42, 0, 150 * TS - g.W), 0.12);
    g.stat('מטבעות', s.coinCount); g.stat('אויבים', s.kills);
  },
  draw: function (g, c) {
    var s = g.state, p = s.p, A = Studio.art, oy = drop(g), cam = s.cam;
    c.save(); c.translate(0, 0); c.fillStyle = A.lin(c, 0, g.H, '#4aa8ff', '#d4f0ff'); c.fillRect(0, 0, g.W, g.H);
    var gx = g.W * 0.78, gy = g.H * 0.16, gl = c.createRadialGradient(gx, gy, 0, gx, gy, 170); gl.addColorStop(0, 'rgba(255,250,210,0.95)'); gl.addColorStop(1, 'rgba(255,250,210,0)'); c.fillStyle = gl; c.fillRect(gx - 170, gy - 170, 340, 340);
    c.fillStyle = '#fff7c2'; c.beginPath(); c.arc(gx, gy, 32, 0, 7); c.fill();
    for (var k = 0; k < 7; k++) A.cloud(c, ((k * 300 - cam * (0.1 + k * 0.02)) % (g.W + 400) + g.W + 400) % (g.W + 400) - 150, 70 + (k % 3) * 60, 0.8 + (k % 2) * 0.4, g.time);
    var fake = { cam: { x: cam, y: 0, zoom: 1 }, W: g.W, H: g.H };
    A.hills(c, fake, 1, '#7fcf8a', g.H - 300, 36, 0.3, g.time); A.hills(c, fake, 2, '#52b46b', g.H - 230, 30, 0.55, g.time);
    c.translate(0, oy); c.translate(-cam, 0); var x0 = Math.max(0, Math.floor(cam / TS)), x1 = Math.min(s.map.w - 1, Math.ceil((cam + g.W) / TS));
    for (var ty = 0; ty < ROWS; ty++) for (var tx = x0; tx <= x1; tx++) { var ch = s.map.at(tx, ty); if (ch === '.') continue; var bump = 0;
      s.pops.forEach(function (q) { if (q.x === tx && q.y === ty) bump = -Math.sin(q.t / 0.25 * Math.PI) * 10; });
      A.block(c, tx * TS, ty * TS + bump, TS, ch === '#' ? (s.map.at(tx, ty - 1) === '#' ? 'stone' : 'grass') : ch === 'B' ? 'brick' : ch === '?' ? 'question' : 'stone'); }
    for (var gy = ROWS * TS; gy < g.H - oy; gy += TS) for (var gx2 = x0; gx2 <= x1; gx2++) if (s.map.at(gx2, ROWS - 1) !== '.') A.block(c, gx2 * TS, gy, TS, 'stone');      // the ground goes on below the level, under the buttons
    A.flag(c, s.flagX, 13 * TS, 6.5 * TS, g.time);
    s.coins.forEach(function (q) { if (!q.got) A.coin(c, q.x, q.y, 11, g.time + q.x * 0.01); });
    s.enemies.forEach(function (e) { if (e.alive) A.blob(c, e.x + e.w / 2, e.y + e.h, 17, g.time + e.x * 0.02, e.hue ? '#8e5bd6' : '#e6735c', e.vx > 0 ? 1 : -1);
      else if (e.squash < 0.5) { c.save(); c.translate(e.x + e.w / 2, e.y + e.h); c.scale(1.3, 0.25); A.blob(c, 0, 0, 17, 0, '#8e5bd6', 1); c.restore(); } });
    var pose = !p.onGround ? (p.vy < 0 ? 'jump' : 'fall') : Math.abs(p.vx) > 30 ? 'run' : 'idle'; var blink = p.inv > 0 && Math.floor(p.inv * 14) % 2;
    if (!blink) A.character(c, p.x + p.w / 2, p.y + p.h, { pose: pose, t: g.time, face: p.face, scale: 0.7, squash: p.squash, head: g.photo(0), shirt: '#e63946', pants: '#2b4c9b', hat: g.photo(0) ? null : '#e63946' });
    c.restore(); A.vignette(c, g, 0.28);
  }
});
// how far down the level is drawn, and where a place of the level is on the screen: the kit draws bursts and floating numbers in screen units
function drop(g) { return Math.min(g.H - ROWS * TS, g.ground - 13 * TS); }
function sx(g, x) { return x - g.state.cam; }
function sy(g, y) { return y + drop(g); }
function hurt(g, p) { p.inv = 1.6; p.vy = -380; p.vx = -p.face * 160; g.hitstop(70); g.hurt(); }
