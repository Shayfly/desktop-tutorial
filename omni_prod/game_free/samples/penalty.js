// Penalty shoot-out. Drag back from the ball like a sling and let go (or aim with the arrows and hold space), beat the keeper in five kicks.
Studio.game({
  title: 'דו-קרב פנדלים', lang: 'he', seed: 5,
  texts: { start: 'משכו את הכדור אחורה וכוונו, ושחררו כדי לבעוט. חמש בעיטות, שלושה שערים לניצחון. במקלדת: חצים לכוון, רווח לתפוס כוח ולשחרר.',
           win: 'ניצחתם בדו-קרב!', lose: 'השוער ניצח הפעם' },
  controls: { pointer: 'drag', buttons: [{ name: 'action', label: '⚽', aria: 'בעיטה' }], move: 'lr' }, theme: { bg: '#0d2b1a', text: '#ffffff', accent: '#ffd166' },
  music: { bpm: 96, root: 45, scale: 'major', energy: 0.45 },
  init: function (g) {
    var s = g.state; s.kick = 0; s.goals = 0; s.phase = 'aim'; s.ball = { x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0 }; s.keeper = { x: 0, dive: 0, dir: 0, t: 0 };
    s.aimX = 0; s.power = 0.5; s.charging = false; s.msg = ''; s.msgT = 0; s.net = 0; s.crowdSeed = []; for (var i = 0; i < 160; i++) s.crowdSeed.push({ x: g.rand(), y: g.rand(), h: g.rand(), p: g.rand() * 6.28 });
    s.aim = { x: 0, y: 0 }; g.track(s.aim); g.track(s.ball, ['x', 'y', 'z']);           // the aim point and the ball: what the finger, the arrows and the kick button move
    reset(g);
  },
  update: function (g, dt, input) {
    var s = g.state, G = geo(g), b = s.ball, k = s.keeper; s.msgT = Math.max(0, s.msgT - dt); s.net = Math.max(0, s.net - dt * 2);
    g.play = { x: 0, y: G.gy - G.gh, w: g.W, h: g.H - (G.gy - G.gh) };           // the pitch: from the top of the goal to the bottom of the screen
    s.aim.x = G.cx + s.aimX * G.gw * 0.46; s.aim.y = G.gy - G.gh * (0.15 + s.power * 0.7);
    if (s.phase === 'aim') {
      k.x = G.cx + Math.sin(g.time * 2.1) * G.gw * 0.12;                       // the keeper shifts while you aim
      var ptr = input.pointer;
      if (ptr.justDown && ptr.y > G.by - 80 && ptr.y < G.by + 140) { s.drag = { x: ptr.x, y: ptr.y }; }
      if (s.drag && ptr.down) { var dx = s.drag.x - ptr.x, dy = ptr.y - s.drag.y; s.aimX = g.clamp(dx / 160, -1, 1); s.power = g.clamp(dy / 200, 0.15, 1); s.aiming = true; }
      if (s.drag && ptr.justUp) { if (s.power > 0.2) shoot(g); s.drag = null; s.aiming = false; }
      if (input.x) { s.aimX = g.clamp(s.aimX + input.x * dt * 1.4, -1, 1); }
      if (input.action) { s.charging = true; s.power = g.clamp(0.15 + ((g.time * 1.1) % 1) * 0.85, 0.15, 1); }
      else if (s.charging) { s.charging = false; shoot(g); }
    } else if (s.phase === 'fly') {
      b.vz -= 520 * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.z = Math.max(0, b.z + b.vz * dt);
      if (b.z === 0 && b.vz < 0) { b.vz *= -0.4; if (Math.abs(b.vz) < 40) b.vz = 0; }
      k.t += dt; if (k.dive === 0 && k.t > 0.12) { k.dive = 1; }
      if (k.dive) { k.x += k.dir * (G.gw * 1.1) * dt * 0.9; k.x = g.clamp(k.x, G.cx - G.gw * 0.55, G.cx + G.gw * 0.55); }
      if (b.y <= G.gy + 6 && !s.judged) { s.judged = true; judge(g, G); }
      if (s.judged && (b.y < G.gy - 60 || g.time - s.at > 2.2)) next(g);
    }
  },
  draw: function (g, c) {
    var s = g.state, G = geo(g), b = s.ball, k = s.keeper, gfx = g.gfx, W = g.W, H = g.H;
    c.fillStyle = gfx.vgrad(c, 0, G.gy, [[0, '#0b1a3a'], [1, '#1d3b73']]); c.fillRect(0, 0, W, G.gy + 40);                      // the stands, at dusk
    s.crowdSeed.forEach(function (p) { var cx = p.x * W, cy = 20 + p.y * (G.gy - 70), jump = Math.sin(g.time * 3 + p.p) * (s.msgT > 0 && s.last === 'goal' ? 6 : 1);
      c.fillStyle = ['#ff6b6b', '#ffd166', '#4da3ff', '#fff', '#7bd88f'][Math.floor(p.h * 5)]; c.globalAlpha = 0.85; gfx.circle(c, cx, cy + jump, 5); c.fill(); c.fillRect(cx - 4, cy + 4 + jump, 8, 9); }); c.globalAlpha = 1;
    [0.18, 0.5, 0.82].forEach(function (fx) { gfx.glow(c, W * fx, 20, 220, '#fff7d6', 0.35); });
    c.fillStyle = '#176b3a'; c.fillRect(0, G.gy, W, H - G.gy);
    for (var i = 0; i < 9; i++) { c.fillStyle = i % 2 ? 'rgba(255,255,255,0.045)' : 'rgba(0,0,0,0.06)'; c.fillRect(0, G.gy + i * (H - G.gy) / 9, W, (H - G.gy) / 9); }
    c.strokeStyle = 'rgba(255,255,255,0.7)'; c.lineWidth = 3; c.strokeRect(G.cx - G.gw * 0.9, G.gy, G.gw * 1.8, G.gh * 2.4); c.beginPath(); c.arc(G.cx, G.by - 10, 4, 0, 7); c.fillStyle = '#fff'; c.fill();
    c.fillStyle = 'rgba(255,255,255,0.12)'; c.fillRect(G.cx - G.gw / 2, G.gy - G.gh, G.gw, G.gh);                               // the net
    c.strokeStyle = 'rgba(255,255,255,0.35)'; c.lineWidth = 1; for (var nx = 0; nx <= 14; nx++) { var xx = G.cx - G.gw / 2 + nx * G.gw / 14 + Math.sin(s.net * 18 + nx) * s.net * 6; c.beginPath(); c.moveTo(xx, G.gy - G.gh); c.lineTo(xx, G.gy); c.stroke(); }
    for (var ny = 0; ny <= 5; ny++) { c.beginPath(); c.moveTo(G.cx - G.gw / 2, G.gy - G.gh + ny * G.gh / 5); c.lineTo(G.cx + G.gw / 2, G.gy - G.gh + ny * G.gh / 5); c.stroke(); }
    c.strokeStyle = '#fff'; c.lineWidth = 7; c.lineCap = 'round'; c.beginPath(); c.moveTo(G.cx - G.gw / 2, G.gy); c.lineTo(G.cx - G.gw / 2, G.gy - G.gh); c.lineTo(G.cx + G.gw / 2, G.gy - G.gh); c.lineTo(G.cx + G.gw / 2, G.gy); c.stroke();
    var A = Studio.art, kd = k.dive ? k.dir : 0; c.save(); c.translate(k.x, G.gy + 6);
    if (k.dive) { c.rotate(kd * Math.min(1.25, k.t * 4) * 0.9); c.translate(0, -26 * Math.min(1, k.t * 5)); }
    A.character(c, 0, 0, { pose: k.dive ? 'jump' : 'idle', t: g.time, face: 1, scale: 0.78, shirt: '#ffb703', pants: '#243b6b', shoes: '#ffffff', hair: '#2a1a10', skin: '#e3b48a' }); c.restore();
    if (s.phase === 'aim') { var tx = G.cx + s.aimX * G.gw * 0.46, ty = G.gy - G.gh * (0.15 + s.power * 0.7); c.strokeStyle = 'rgba(255,209,102,0.9)'; c.lineWidth = 4; c.setLineDash([10, 10]); c.beginPath(); c.moveTo(b.x, b.y); c.lineTo(tx, ty); c.stroke(); c.setLineDash([]);
      gfx.circle(c, tx, ty, 10); c.strokeStyle = '#ffd166'; c.stroke(); var pw = G.gw * 0.5, py2 = H - g.safe.bottom - 40; c.fillStyle = 'rgba(0,0,0,0.4)'; gfx.rrect(c, G.cx - pw / 2, py2, pw, 14, 7); c.fill(); c.fillStyle = s.power > 0.8 ? '#ff5d5d' : '#7bd88f'; gfx.rrect(c, G.cx - pw / 2, py2, pw * s.power, 14, 7); c.fill(); }
    var kickT = s.phase === 'fly' ? Math.max(0, 1 - (g.time - s.at) * 4) : 0, kx = G.cx - 52;
    A.character(c, kx, G.by + 34, { pose: s.phase === 'fly' ? 'kick' : 'idle', k: s.phase === 'fly' ? 0.2 + kickT * 0.8 : 0, t: g.time, face: 1, scale: 0.95, shirt: '#e63946', pants: '#ffffff', shoes: '#222', hair: '#4a2f1b', head: g.photo(0) });
    var r = Math.max(8, 15 - Math.min(7, (G.by - b.y) / 55)); A.shadow(c, b.x + 3, b.y + r * 0.8, r * 1.1, r * 0.35, 0.35); A.ball(c, b.x, b.y - b.z * 0.5, r, b.x * 0.05 + g.time * (s.phase === 'fly' ? 14 : 0), 'soccer');
    for (var kk = 0; kk < 5; kk++) { c.fillStyle = kk < s.kick ? (s.results && s.results[kk] ? '#7bd88f' : '#ff5d5d') : 'rgba(255,255,255,0.3)'; gfx.circle(c, g.rtl ? W - 28 - kk * 26 : 28 + kk * 26, H - g.safe.bottom - 22, 9); c.fill(); }
    if (s.msgT > 0) { var sc = 1 + Math.sin(Math.min(1, (1.2 - s.msgT) * 5) * Math.PI) * 0.15; c.save(); c.translate(W / 2, H * 0.36); c.scale(sc, sc); gfx.text(c, s.msg, 0, 0, { size: 54, color: s.last === 'goal' ? '#ffd166' : '#fff' }); c.restore(); }
  }
});
function geo(g) { var gw = Math.min(g.W * 0.7, 520), gh = gw * 0.34, gy = g.H * 0.3; return { cx: g.W / 2, gw: gw, gh: gh, gy: gy, by: (g.H - g.safe.bottom) * 0.74 }; }
function reset(g) { var s = g.state, G = geo(g); s.ball.x = G.cx; s.ball.y = G.by; s.ball.z = 0; s.ball.vx = s.ball.vy = s.ball.vz = 0; s.keeper.x = G.cx; s.keeper.dive = 0; s.keeper.t = 0; s.keeper.dir = 0; s.phase = 'aim'; s.judged = false; s.power = 0.5; s.aimX = 0; }
function shoot(g) {
  var s = g.state, G = geo(g), b = s.ball, tx = G.cx + s.aimX * G.gw * 0.46, ty = G.gy - G.gh * (0.15 + s.power * 0.7), T = 0.45 - s.power * 0.15;
  b.vx = (tx - b.x) / T; b.vy = (ty - b.y) / T; b.vz = 260 * s.power; s.phase = 'fly'; s.at = g.time; s.kick += 1; s.shotX = tx; s.shotY = ty; s.judged = false;
  var guess = g.rand() < 0.7 ? Math.sign(tx - G.cx) || 1 : -(Math.sign(tx - G.cx) || 1); s.keeper.dir = guess; s.keeper.t = 0;
  g.sound.play('kick'); g.sound.play('swoosh'); g.shake(0.15); g.burst(b.x, b.y, { n: 8, color: '#2c8a50', speed: 120, life: 0.4 });
}
function judge(g, G) {
  var s = g.state, k = s.keeper, tx = s.ball.x, inside = Math.abs(tx - G.cx) < G.gw / 2 && s.ball.y <= G.gy + 6 && s.shotY >= G.gy - G.gh - 2, saved = Math.abs(tx - k.x) < 44 && k.dive;
  s.results = s.results || [];
  if (!inside) { s.last = 'miss'; s.msg = 'מחוץ למסגרת'; s.results.push(false); g.sound.play('lose'); g.flash('#ff2d55', 0.12); }
  else if (saved) { s.last = 'save'; s.msg = 'נעצר!'; s.results.push(false); g.sound.play('hit'); g.shake(0.4); g.burst(k.x, G.gy - 40, { n: 16, color: '#ffb703', speed: 260 }); }
  else { s.last = 'goal'; s.msg = 'שער!'; s.results.push(true); s.goals += 1; s.net = 1; g.addScore(100 + (s.power > 0.8 ? 50 : 0), tx, G.gy - 50); g.sound.play('win'); g.sound.play('crowd'); g.shake(0.35); g.hitstop(80);
    g.burst(tx, G.gy - 30, { n: 60, color: ['#ffd166', '#fff', '#ff5d5d'], speed: 380, life: 1.2, shape: 'square', size: 7 }); g.flash('#ffd166', 0.2); }
  s.msgT = 1.2; g.stat('שערים', s.goals + ' / ' + s.kick);
}
function next(g) { var s = g.state; if (s.kick >= 5) { s.goals >= 3 ? g.win() : g.lose(); return; } reset(g); }
