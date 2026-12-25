// Downhill slalom. Steer by dragging (or the arrow keys), pass between the flags for a combo, dodge trees and rocks.
Studio.game({
  title: 'מורד הקרח', lang: 'he', seed: 11, lives: 3,
  texts: { start: 'גררו שמאלה וימינה כדי לגלוש בין הדגלים. חצו את הדגלים ברצף לקומבו, והתחמקו מעצים וסלעים.', keys: 'במקלדת: החצים ימינה ושמאלה.',
           win: 'חציתם את קו הסיום!', lose: 'התרסקתם בהר' },
  controls: { pointer: 'drag' }, theme: { bg: '#cfe6f7', text: '#ffffff', accent: '#ff5d5d' },
  music: { bpm: 122, root: 50, scale: 'pent', energy: 0.7 },
  init: function (g) {
    var s = g.state; s.x = g.W / 2; s.vx = 0; s.dist = 0; s.speed = 280; s.items = []; s.nextAt = 120; s.inv = 0; s.combo = 0; s.gates = 0; s.trail = [];
    s.finished = false; s.lean = 0; s.bands = 0; s.target = 2600;
    g.track(s, ['x']);                                                 // the skier's side position: what a finger or a key moves
  },
  update: function (g, dt, input) {
    var s = g.state, W = g.W, py = g.H * 0.28;
    g.play = { x: 0, y: 0, w: g.W, h: g.H };                          // the slope fills the whole screen
    s.speed = 280 + Math.min(300, s.dist / 9);                      // the run gets faster: the difficulty curve
    var want = s.x;
    if (input.pointer.down) want = input.pointer.x; else if (input.x) want = s.x + input.x * 420 * dt * 3;
    var dx = g.clamp(want - s.x, -520 * dt * (1 + s.speed / 500), 520 * dt * (1 + s.speed / 500));
    s.vx = g.lerp(s.vx, dx / dt, 0.25); s.x = g.clamp(s.x + dx, 36, W - 36); s.lean = g.lerp(s.lean, g.clamp(s.vx / 520, -1, 1), 0.2);
    s.dist += s.speed * dt / 10; s.bands += s.speed * dt; if (s.inv > 0) s.inv -= dt;
    var density = Math.max(70, 150 - s.dist / 40);
    while (s.nextAt < s.dist + g.H / 10 + 10 && !s.finished) {
      var r = g.rand(), y = g.H + 60 + (s.nextAt - s.dist) * 10;
      if (s.nextAt > s.target) { s.items.push({ t: 'finish', x: W / 2, y: y, done: false }); s.finished = true; break; }
      if (r < 0.34) { var gx = 120 + g.rand() * (W - 240), gap = Math.max(96, 150 - s.dist / 40); s.items.push({ t: 'gate', x: gx, y: y, gap: gap, done: false, hue: g.rand() < 0.5 ? 0 : 1 }); }
      else { var n = 1 + (g.rand() < 0.4 ? 1 : 0); for (var i = 0; i < n; i++) s.items.push({ t: g.rand() < 0.8 ? 'tree' : 'rock', x: 40 + g.rand() * (W - 80), y: y + i * 34, k: g.rand() }); }
      s.nextAt += density / 10 * (0.8 + g.rand() * 0.9) * 2;
    }
    s.trail.push({ x: s.x, y: py + 16 }); s.trail.forEach(function (p) { p.y -= s.speed * dt; }); while (s.trail.length && s.trail[0].y < -20) s.trail.shift();
    if (Math.abs(s.vx) > 220 && g.steps % 2 === 0) g.burst(s.x, py + 18, { n: 2, speed: 90, life: 0.5, gravity: 40, size: 4, color: '#ffffff', angle: s.vx > 0 ? Math.PI : 0, spread: 1.2 });
    for (var j = s.items.length - 1; j >= 0; j--) {
      var it = s.items[j]; var prev = it.y; it.y -= s.speed * dt;
      if (it.t === 'gate' && !it.done && prev >= py && it.y < py) {
        it.done = true;
        if (Math.abs(s.x - it.x) < it.gap / 2) { s.combo += 1; s.gates += 1; g.addScore(10 * s.combo, it.x, py - 30); g.sound.tone({ type: 'triangle', freq: 520 * Math.pow(1.06, Math.min(12, s.combo)), dur: 0.14, vol: 0.2 });
          g.burst(it.x, py, { n: 10, color: it.hue ? '#4da3ff' : '#ff5d5d', speed: 200, glow: true }); if (s.combo > 2) g.floatText(s.x, py - 60, 'x' + s.combo, { size: 30 }); }
        else { if (s.combo > 2) g.floatText(s.x, py - 50, '✕', { color: '#ff5d5d' }); s.combo = 0; g.sound.play('swoosh'); }
      }
      if ((it.t === 'tree' || it.t === 'rock') && s.inv <= 0) {
        var r = it.t === 'tree' ? 14 : 18, ddx = it.x - s.x, ddy = (it.y + (it.t === 'tree' ? 30 : 0)) - (py + 8);
        if (ddx * ddx + ddy * ddy < (r + 12) * (r + 12)) { s.inv = 1.4; s.combo = 0; s.vx = -ddx * 6; g.hitstop(70); g.shake(0.6); g.burst(s.x, py + 10, { n: 22, color: ['#fff', '#cfe6f7', '#9fc5e8'], speed: 320, size: 6 });
          g.sound.play('hit'); g.hurt(); }
      }
      if (it.t === 'finish' && !it.done && prev >= py && it.y < py) { it.done = true; g.addScore(200, s.x, py - 40); g.burst(g.W / 2, py, { n: 90, color: ['#ff5d5d', '#ffd166', '#4da3ff', '#7bd88f'], speed: 420, life: 1.4, size: 8, shape: 'square' }); g.win(); }
      if (it.y < -120) s.items.splice(j, 1);
    }
    g.stat('מטרים', Math.floor(s.dist)); g.stat('דגלים', s.gates);
  },
  draw: function (g, c) {
    var s = g.state, W = g.W, H = g.H, py = H * 0.28, gfx = g.gfx;
    c.fillStyle = gfx.vgrad(c, 0, H, [[0, '#f4fbff'], [1, '#d6e9f8']]); c.fillRect(0, 0, W, H);
    for (var b = 0; b < 12; b++) { var by = ((b * 150 - s.bands * 0.6) % (H + 150) + H + 150) % (H + 150) - 75; c.fillStyle = 'rgba(160,200,235,0.16)'; c.fillRect(0, by, W, 38); }
    for (var q = 0; q < 26; q++) { var sx = (q * 97) % W, sy = (((q * 211) - s.bands * (0.5 + (q % 3) * 0.2)) % H + H) % H; c.fillStyle = 'rgba(255,255,255,0.85)'; c.fillRect(sx, sy, 2.5, 2.5); }
    c.lineCap = 'round'; for (var side = -1; side <= 1; side += 2) { c.beginPath(); s.trail.forEach(function (p, i) { c[i ? 'lineTo' : 'moveTo'](p.x + side * 5, p.y); }); c.strokeStyle = 'rgba(120,160,200,0.45)'; c.lineWidth = 3; c.stroke(); }
    s.items.slice().sort(function (a, b) { return a.y - b.y; }).forEach(function (it) {
      if (it.t === 'tree') { gfx.shadow(c, it.x + 10, it.y + 34, 20, 7, 0.22); c.fillStyle = '#6b4a2f'; c.fillRect(it.x - 3, it.y + 18, 6, 16);
        [0, 1, 2].forEach(function (i) { c.fillStyle = ['#2e7d4f', '#37935b', '#43a96a'][i]; c.beginPath(); c.moveTo(it.x, it.y - 22 + i * 14); c.lineTo(it.x + 24 - i * 3, it.y + 12 + i * 8); c.lineTo(it.x - 24 + i * 3, it.y + 12 + i * 8); c.closePath(); c.fill(); });
        c.fillStyle = 'rgba(255,255,255,0.9)'; c.beginPath(); c.moveTo(it.x, it.y - 22); c.lineTo(it.x + 7, it.y - 8); c.lineTo(it.x - 7, it.y - 8); c.closePath(); c.fill(); }
      else if (it.t === 'rock') { gfx.shadow(c, it.x + 6, it.y + 14, 20, 6, 0.22); c.fillStyle = '#7d8794'; gfx.rrect(c, it.x - 18, it.y - 8, 36, 24, 10); c.fill(); c.fillStyle = '#a3adbb'; gfx.rrect(c, it.x - 14, it.y - 8, 20, 10, 6); c.fill(); }
      else if (it.t === 'gate') { [-1, 1].forEach(function (sd) { var fx = it.x + sd * it.gap / 2; c.fillStyle = '#3b4252'; c.fillRect(fx - 2, it.y - 34, 4, 40);
          c.fillStyle = it.hue ? '#4da3ff' : '#ff5d5d'; c.beginPath(); c.moveTo(fx + 2, it.y - 34); c.lineTo(fx + 2 + sd * 26, it.y - 26); c.lineTo(fx + 2, it.y - 18); c.closePath(); c.fill(); });
        if (!it.done) { c.strokeStyle = 'rgba(255,255,255,0.5)'; c.setLineDash([6, 8]); c.beginPath(); c.moveTo(it.x - it.gap / 2, it.y); c.lineTo(it.x + it.gap / 2, it.y); c.stroke(); c.setLineDash([]); } }
      else if (it.t === 'finish') { var cw = 24; for (var k = 0; k * cw < W; k++) { c.fillStyle = (k % 2) ? '#111' : '#fff'; c.fillRect(k * cw, it.y - 10, cw, 12); c.fillStyle = (k % 2) ? '#fff' : '#111'; c.fillRect(k * cw, it.y + 2, cw, 12); } }
    });
    var blink = s.inv > 0 && Math.floor(s.inv * 12) % 2; if (!blink) {
      gfx.shadow(c, s.x + 6, py + 26, 16, 6, 0.3); c.save(); c.translate(s.x, py); c.rotate(s.lean * 0.35);
      c.fillStyle = '#222'; c.fillRect(-9, -2, 4, 36); c.fillRect(5, -2, 4, 36);
      c.fillStyle = '#ff5d5d'; gfx.rrect(c, -9, -16, 18, 24, 7); c.fill(); c.fillStyle = '#ffd1a8'; gfx.circle(c, 0, -22, 7); c.fill(); c.fillStyle = '#1b2a41'; c.beginPath(); c.arc(0, -24, 8, Math.PI, 0); c.fill(); c.restore(); }
    if (s.speed > 420) { c.strokeStyle = 'rgba(255,255,255,0.35)'; c.lineWidth = 2; for (var l = 0; l < 10; l++) { var lx = (l * 83 + 17) % W, ly = ((l * 131 - s.bands * 1.6) % H + H) % H; c.beginPath(); c.moveTo(lx, ly); c.lineTo(lx, ly + 36); c.stroke(); } }
  }
});
