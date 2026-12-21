/* 148AI Studio Art: a cartoon drawing library, the look of a polished 2000s casual game (thick ink outlines, gradients on every shape, rim light,
 * soft shadows, squash and stretch, animated characters) in code, so a game written against the kit does not look like coloured rectangles.
 *
 * Everything draws on the 2D context you are given, in world units, and is deterministic: the same arguments draw the same picture. The caller
 * passes the time (t, in seconds) for animation, so a replay draws the same frame. Nothing here loads anything; a photo is an Image the kit
 * already loaded (g.photo(i)) and passed in as `head`.
 */
(function () {
  'use strict';
  var INK = '#1b1737';
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function hex(h) { var n = parseInt(h.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; }
  function rgb(a) { return 'rgb(' + Math.round(clamp(a[0], 0, 255)) + ',' + Math.round(clamp(a[1], 0, 255)) + ',' + Math.round(clamp(a[2], 0, 255)) + ')'; }
  function shade(h, f) { var a = hex(h); return rgb(a.map(function (v) { return f > 0 ? v + (255 - v) * f : v * (1 + f); })); }
  function mix(h1, h2, t) { var a = hex(h1), b = hex(h2); return rgb(a.map(function (v, i) { return v + (b[i] - v) * t; })); }
  function lin(c, y0, y1, top, bottom) { var g = c.createLinearGradient(0, y0, 0, y1); g.addColorStop(0, top); g.addColorStop(1, bottom); return g; }
  function body(c, x, y, w, h, color) {      // a shaded rounded body part with an ink outline and a rim light on its upper-left edge
    var r = Math.min(w, h) / 2.2; c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
    c.fillStyle = lin(c, y, y + h, shade(color, 0.28), shade(color, -0.22)); c.fill(); c.lineWidth = 3; c.lineJoin = 'round'; c.strokeStyle = INK; c.stroke();
    c.save(); c.clip(); c.fillStyle = 'rgba(255,255,255,0.22)'; c.fillRect(x + 2, y + 2, w * 0.28, h); c.restore(); }
  function limb(c, x0, y0, x1, y1, w, color) {   // a thick rounded limb: ink pass then colour pass then a highlight
    c.lineCap = 'round'; c.strokeStyle = INK; c.lineWidth = w + 6; c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
    c.strokeStyle = color; c.lineWidth = w; c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
    c.strokeStyle = 'rgba(255,255,255,0.28)'; c.lineWidth = w * 0.3; c.beginPath(); c.moveTo(x0 - w * 0.18, y0); c.lineTo(x1 - w * 0.18, y1); c.stroke(); }
  function shadow(c, x, y, rx, ry, a) { c.save(); c.globalAlpha = a === undefined ? 0.32 : a; var g = c.createRadialGradient(x, y, 0, x, y, rx); g.addColorStop(0, '#000'); g.addColorStop(1, 'rgba(0,0,0,0)');
    c.translate(0, y); c.scale(1, ry / rx); c.translate(0, -y); c.fillStyle = g; c.beginPath(); c.arc(x, y, rx, 0, 7); c.fill(); c.restore(); }
  function ball(c, x, y, r, rot, kind) {
    var g = c.createRadialGradient(x - r * 0.35, y - r * 0.4, r * 0.1, x, y, r); g.addColorStop(0, '#ffffff'); g.addColorStop(1, kind === 'plain' ? '#cfd6e6' : '#d8dde8');
    c.beginPath(); c.arc(x, y, r, 0, 7); c.fillStyle = g; c.fill();
    if (kind !== 'plain') { c.save(); c.clip(); c.fillStyle = INK; var a; for (a = 0; a < 5; a++) { var ang = rot + a * 1.2566, px = x + Math.cos(ang) * r * 0.62, py = y + Math.sin(ang) * r * 0.62;
        c.beginPath(); for (var k = 0; k < 5; k++) { var t = ang + k * 1.2566; c[k ? 'lineTo' : 'moveTo'](px + Math.cos(t) * r * 0.3, py + Math.sin(t) * r * 0.3); } c.closePath(); c.fill(); }
      c.beginPath(); for (a = 0; a < 5; a++) { var t2 = rot + a * 1.2566 + 0.6283; c[a ? 'lineTo' : 'moveTo'](x + Math.cos(t2) * r * 0.32, y + Math.sin(t2) * r * 0.32); } c.closePath(); c.fill(); c.restore(); }
    c.lineWidth = Math.max(2, r * 0.12); c.strokeStyle = INK; c.beginPath(); c.arc(x, y, r, 0, 7); c.stroke();
    c.fillStyle = 'rgba(255,255,255,0.8)'; c.beginPath(); c.ellipse(x - r * 0.38, y - r * 0.45, r * 0.22, r * 0.12, -0.6, 0, 7); c.fill(); }

  // ---- the character: a big-headed cartoon person with a skeleton of simple joints. o: {pose, t, face (1|-1), scale, skin, shirt, pants, shoes, hair, hat, head (an Image: a photo)}
  function character(c, x, y, o) {
    o = o || {}; var s = o.scale || 1, face = o.face === -1 ? -1 : 1, t = o.t || 0, pose = o.pose || 'idle';
    var skin = o.skin || '#f2c9a0', shirt = o.shirt || '#e63946', pants = o.pants || '#2b4c9b', shoes = o.shoes || '#f1f1f1', hair = o.hair || '#4a2f1b';
    var sq = o.squash === undefined ? 0 : o.squash, sx = 1 + sq * 0.35, sy = 1 - sq * 0.35;
    var run = Math.sin(t * 13), run2 = Math.sin(t * 13 + Math.PI), bob = 0, lean = 0, la = 0, ra = 0, ll = 0, rl = 0, armUp = 0;
    if (pose === 'idle') { bob = Math.sin(t * 3) * 1.2; la = Math.sin(t * 3) * 0.08; ra = -la; }
    else if (pose === 'run') { bob = Math.abs(run) * -3; lean = 0.18; la = run * 0.9; ra = run2 * 0.9; ll = run * 0.8; rl = run2 * 0.8; }
    else if (pose === 'jump') { lean = 0.08; la = -2.4; ra = -2.0; ll = -0.5; rl = 0.7; }
    else if (pose === 'fall') { la = -1.2; ra = -0.9; ll = 0.4; rl = -0.3; lean = -0.05; }
    else if (pose === 'kick') { var k = clamp(o.k === undefined ? Math.sin(t * 10) : o.k, -1, 1); lean = -0.08 * k; rl = -1.7 * k; ll = 0.4 * k; la = 1.0 * k; ra = -0.9 * k; }
    else if (pose === 'celebrate') { bob = -Math.abs(Math.sin(t * 8)) * 8; la = -2.7 + Math.sin(t * 16) * 0.3; ra = -2.7 - Math.sin(t * 16) * 0.3; ll = 0.2; rl = -0.2; }
    else if (pose === 'hurt') { lean = -0.25; la = -1.6; ra = -1.2; ll = 0.5; rl = -0.4; }
    c.save(); c.translate(x, y); c.scale(face * s * sx, s * sy); shadow(c, 0, 0, 24, 6, 0.28); c.translate(0, bob); c.rotate(lean * face * face);
    var hipY = -26, shY = -52;
    // legs (behind arm and body): thigh+shin as one limb swinging from the hip
    [[-7, rl, '#000'], [7, ll, '#000']].forEach(function (L) { var ang = L[1], fx = L[0] + Math.sin(ang) * 22, fy = hipY + Math.cos(ang) * 22 * (pose === 'jump' ? 0.8 : 1);
      limb(c, L[0], hipY, fx, fy, 10, pants); c.fillStyle = shoes; c.strokeStyle = INK; c.lineWidth = 3; c.beginPath(); c.ellipse(fx + 4, fy + 1, 9, 5.5, 0, 0, 7); c.fill(); c.stroke();
      c.fillStyle = shade(shoes, -0.3); c.fillRect(fx - 4, fy + 3, 16, 2.5); });
    // far arm, body, near arm
    limb(c, -9, shY + 4, -9 + Math.sin(la) * 19, shY + 4 + Math.cos(la) * 19, 8, shirt);
    body(c, -13, shY, 26, 28, shirt);
    c.fillStyle = shade(shirt, 0.5); c.fillRect(-13, shY + 11, 26, 4);                  // a stripe: a shirt is not a flat block
    c.fillStyle = pants; c.strokeStyle = INK; c.lineWidth = 3; c.fillRect(-13, hipY - 2, 26, 6); c.strokeRect(-13, hipY - 2, 26, 6);
    var ax = 9 + Math.sin(ra) * 19, ay = shY + 4 + Math.cos(ra) * 19; limb(c, 9, shY + 4, ax, ay, 8, shirt);
    c.fillStyle = skin; c.strokeStyle = INK; c.lineWidth = 2.5; [[-9 + Math.sin(la) * 19, shY + 4 + Math.cos(la) * 19], [ax, ay]].forEach(function (h) { c.beginPath(); c.arc(h[0], h[1], 4.5, 0, 7); c.fill(); c.stroke(); });
    // head: a big circle, photo or drawn
    var hx = 2 + lean * 6, hy = shY - 22 + (pose === 'run' ? Math.sin(t * 26) * 0.8 : 0), hr = 22;
    c.fillStyle = skin; c.strokeStyle = INK; c.lineWidth = 3.5; c.beginPath(); c.arc(hx, hy, hr, 0, 7); c.fill();
    if (o.head && o.head.complete && o.head.naturalWidth) {
      c.save(); c.beginPath(); c.arc(hx, hy, hr, 0, 7); c.clip(); var iw = o.head.naturalWidth, ih = o.head.naturalHeight, side = Math.min(iw, ih), sxp = (iw - side) / 2, syp = Math.max(0, Math.min(ih - side, (ih - side) * (o.focusY === undefined ? 0.25 : o.focusY)));
      c.filter = 'saturate(1.25) contrast(1.08)'; c.drawImage(o.head, sxp, syp, side, side, hx - hr, hy - hr, hr * 2, hr * 2); c.filter = 'none';
      var rim = c.createRadialGradient(hx - 6, hy - 8, hr * 0.5, hx, hy, hr); rim.addColorStop(0, 'rgba(255,255,255,0)'); rim.addColorStop(1, 'rgba(0,0,0,0.22)'); c.fillStyle = rim; c.fillRect(hx - hr, hy - hr, hr * 2, hr * 2); c.restore();
    } else {
      c.save(); c.beginPath(); c.arc(hx, hy, hr, 0, 7); c.clip(); c.fillStyle = lin(c, hy - hr, hy + hr, shade(skin, 0.15), shade(skin, -0.12)); c.fillRect(hx - hr, hy - hr, hr * 2, hr * 2);
      c.fillStyle = hair; c.beginPath(); c.ellipse(hx - 2, hy - hr * 0.62, hr * 1.05, hr * 0.62, 0, 0, 7); c.fill(); c.restore();
      var blink = Math.sin(t * 1.7) > 0.985 ? 0.15 : 1; c.fillStyle = '#fff'; [[hx + 3, hy + 1], [hx + 13, hy + 1]].forEach(function (e) { c.beginPath(); c.ellipse(e[0], e[1], 4.6, 5.4 * blink, 0, 0, 7); c.fill(); c.lineWidth = 1.6; c.stroke(); });
      c.fillStyle = INK; [[hx + 4.5, hy + 1.5], [hx + 14.5, hy + 1.5]].forEach(function (e) { c.beginPath(); c.arc(e[0], e[1], 2.2, 0, 7); c.fill(); });
      c.lineWidth = 2.4; c.beginPath(); c.arc(hx + 9, hy + 9, pose === 'hurt' ? 3 : 6, pose === 'hurt' ? 0 : 0.15 * Math.PI, pose === 'hurt' ? 7 : 0.85 * Math.PI); c.stroke(); }
    c.beginPath(); c.arc(hx, hy, hr, 0, 7); c.lineWidth = 3.5; c.strokeStyle = INK; c.stroke();
    if (o.hat) { c.fillStyle = o.hat; c.lineWidth = 3; c.beginPath(); c.ellipse(hx + 2, hy - hr + 3, hr * 0.95, 9, -0.05, Math.PI, 0); c.fill(); c.stroke(); c.fillRect(hx - hr * 0.2, hy - hr + 1, hr * 1.5, 6); c.strokeRect(hx - hr * 0.2, hy - hr + 1, hr * 1.5, 6); }
    c.restore();
  }

  // ---- props
  function tree(c, x, y, s, kind) {
    s = s || 1; shadow(c, x + 8 * s, y, 26 * s, 6 * s, 0.25);
    if (kind === 'pine') { c.fillStyle = '#6b4a2f'; c.strokeStyle = INK; c.lineWidth = 3; c.fillRect(x - 5 * s, y - 16 * s, 10 * s, 16 * s); c.strokeRect(x - 5 * s, y - 16 * s, 10 * s, 16 * s);
      [0, 1, 2].forEach(function (i) { var w = (34 - i * 7) * s, ty = y - (14 + i * 22) * s; c.beginPath(); c.moveTo(x, ty - 34 * s); c.lineTo(x + w, ty); c.lineTo(x - w, ty); c.closePath();
        c.fillStyle = lin(c, ty - 34 * s, ty, ['#4caf6a', '#3d9a5b', '#2f8449'][i], '#1f6a3a'); c.fill(); c.stroke();
        c.fillStyle = 'rgba(255,255,255,0.85)'; c.beginPath(); c.moveTo(x, ty - 34 * s); c.lineTo(x + w * 0.34, ty - 34 * s + 12 * s); c.quadraticCurveTo(x, ty - 26 * s, x - w * 0.34, ty - 34 * s + 12 * s); c.closePath(); c.fill(); }); return; }
    c.fillStyle = '#7a5230'; c.strokeStyle = INK; c.lineWidth = 3; c.beginPath(); c.moveTo(x - 7 * s, y); c.lineTo(x - 4 * s, y - 40 * s); c.lineTo(x + 4 * s, y - 40 * s); c.lineTo(x + 7 * s, y); c.closePath(); c.fill(); c.stroke();
    [[-16, -58, 26], [14, -62, 28], [0, -80, 30], [-4, -50, 28]].forEach(function (b, i) { var bx = x + b[0] * s, by = y + b[1] * s, r = b[2] * s; var g = c.createRadialGradient(bx - r * 0.35, by - r * 0.4, r * 0.1, bx, by, r);
      g.addColorStop(0, '#9be36f'); g.addColorStop(1, '#3f9b4a'); c.fillStyle = g; c.beginPath(); c.arc(bx, by, r, 0, 7); c.fill(); c.stroke(); });
  }
  function cloud(c, x, y, s, t) { s = s || 1; var d = Math.sin((t || 0) * 0.4 + x) * 4 * s; c.save(); c.translate(x + d, y);
    [[0, 0, 26], [-24, 8, 18], [26, 8, 20], [-6, -12, 20], [14, -6, 18]].forEach(function (p) { c.fillStyle = lin(c, (p[1] - p[2]) * s, (p[1] + p[2]) * s, '#ffffff', '#dfe9f7'); c.beginPath(); c.arc(p[0] * s, p[1] * s, p[2] * s, 0, 7); c.fill(); });
    c.restore(); }
  function coin(c, x, y, r, t) { r = r || 12; var w = Math.abs(Math.cos((t || 0) * 4)) * 0.85 + 0.15; c.save(); c.translate(x, y); c.scale(w, 1);
    var g = c.createRadialGradient(-r * 0.3, -r * 0.3, r * 0.1, 0, 0, r); g.addColorStop(0, '#fff3a6'); g.addColorStop(0.6, '#ffc72c'); g.addColorStop(1, '#d68a00'); c.fillStyle = g; c.beginPath(); c.arc(0, 0, r, 0, 7); c.fill();
    c.lineWidth = 3; c.strokeStyle = INK; c.stroke(); c.lineWidth = 2; c.strokeStyle = 'rgba(160,90,0,0.7)'; c.beginPath(); c.arc(0, 0, r * 0.62, 0, 7); c.stroke(); c.restore();
    c.fillStyle = 'rgba(255,255,255,' + (0.5 + 0.5 * Math.sin((t || 0) * 6 + x)) * 0.8 + ')'; c.fillRect(x + r * 0.5, y - r * 1.2, 2, 8); c.fillRect(x + r * 0.5 - 3, y - r * 1.2 + 3, 8, 2); }
  function star(c, x, y, r, t, color) { var rot = (t || 0) * 1.5, pts = []; for (var i = 0; i < 10; i++) { var a = rot + i * Math.PI / 5 - Math.PI / 2, rr = i % 2 ? r * 0.46 : r; pts.push([x + Math.cos(a) * rr, y + Math.sin(a) * rr]); }
    c.beginPath(); pts.forEach(function (p, i) { c[i ? 'lineTo' : 'moveTo'](p[0], p[1]); }); c.closePath(); var g = c.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, '#fff7b0'); g.addColorStop(1, color || '#ffb703');
    c.fillStyle = g; c.fill(); c.lineWidth = 3; c.lineJoin = 'round'; c.strokeStyle = INK; c.stroke(); }
  function block(c, x, y, size, kind) { var s = size; c.save(); c.translate(x, y);
    if (kind === 'grass') { c.fillStyle = lin(c, 0, s, '#a0693a', '#6f4424'); c.fillRect(0, 0, s, s); c.fillStyle = 'rgba(0,0,0,0.12)'; [[6, 18, 6], [20, 28, 5], [28, 14, 4]].forEach(function (d) { c.beginPath(); c.arc(d[0] * s / 40, d[1] * s / 40, d[2] * s / 40, 0, 7); c.fill(); });
      c.fillStyle = lin(c, 0, s * 0.3, '#7ddc5b', '#3fa43a'); c.beginPath(); c.moveTo(0, 0); c.lineTo(s, 0); c.lineTo(s, s * 0.26); for (var i = 5; i >= 0; i--) c.quadraticCurveTo(s * (i + 0.5) / 6, s * 0.42, s * i / 6, s * 0.26); c.closePath(); c.fill(); }
    else if (kind === 'brick') { c.fillStyle = lin(c, 0, s, '#e0824a', '#b5532a'); c.fillRect(0, 0, s, s); c.strokeStyle = 'rgba(70,20,5,0.55)'; c.lineWidth = 2; for (var r = 1; r < 3; r++) { c.beginPath(); c.moveTo(0, s * r / 3); c.lineTo(s, s * r / 3); c.stroke(); }
      for (var rr = 0; rr < 3; rr++) { var off = rr % 2 ? s / 4 : 0; [off + s / 2].forEach(function (vx) { c.beginPath(); c.moveTo(vx, s * rr / 3); c.lineTo(vx, s * (rr + 1) / 3); c.stroke(); }); } }
    else if (kind === 'question') { c.fillStyle = lin(c, 0, s, '#ffd24a', '#e39b0f'); c.fillRect(0, 0, s, s); c.fillStyle = '#7a3e00'; c.font = '900 ' + (s * 0.62) + 'px system-ui,sans-serif'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText('?', s / 2, s / 2 + 2); }
    else { c.fillStyle = lin(c, 0, s, '#9aa7bd', '#5d6b86'); c.fillRect(0, 0, s, s); }
    c.fillStyle = 'rgba(255,255,255,0.28)'; c.fillRect(0, 0, s, 3); c.fillRect(0, 0, 3, s); c.fillStyle = 'rgba(0,0,0,0.25)'; c.fillRect(0, s - 3, s, 3); c.fillRect(s - 3, 0, 3, s);
    c.lineWidth = 2.5; c.strokeStyle = INK; c.strokeRect(0, 0, s, s); c.restore(); }
  function flag(c, x, y, h, t, color) { c.strokeStyle = INK; c.lineWidth = 8; c.lineCap = 'round'; c.beginPath(); c.moveTo(x, y); c.lineTo(x, y - h); c.stroke(); c.strokeStyle = '#e8edf5'; c.lineWidth = 4; c.beginPath(); c.moveTo(x, y); c.lineTo(x, y - h); c.stroke();
    c.beginPath(); c.moveTo(x + 2, y - h); for (var i = 0; i <= 8; i++) c.lineTo(x + 2 + i * 6, y - h + 6 + Math.sin((t || 0) * 5 + i * 0.7) * 3); for (var j = 8; j >= 0; j--) c.lineTo(x + 2 + j * 6, y - h + 30 + Math.sin((t || 0) * 5 + j * 0.7) * 3); c.closePath();
    c.fillStyle = color || '#e63946'; c.fill(); c.lineWidth = 3; c.lineJoin = 'round'; c.strokeStyle = INK; c.stroke(); c.fillStyle = '#ffd166'; c.beginPath(); c.arc(x, y - h, 7, 0, 7); c.fill(); c.stroke(); }
  // a walking enemy: a round blob with angry brows and little feet
  function blob(c, x, y, r, t, color, face) { color = color || '#8e5bd6'; var sq = Math.sin((t || 0) * 9) * 0.06; c.save(); c.translate(x, y); c.scale(1 + sq, 1 - sq); shadow(c, 0, 0, r * 1.1, r * 0.26, 0.28);
    var g = c.createRadialGradient(-r * 0.3, -r * 1.3, r * 0.1, 0, -r, r * 1.2); g.addColorStop(0, shade(color, 0.35)); g.addColorStop(1, shade(color, -0.25)); c.fillStyle = g; c.beginPath(); c.ellipse(0, -r * 0.9, r, r * 0.95, 0, 0, 7); c.fill(); c.lineWidth = 3; c.strokeStyle = INK; c.stroke();
    var f = face === -1 ? -1 : 1; c.fillStyle = '#fff'; [-0.35, 0.35].forEach(function (d) { c.beginPath(); c.ellipse(d * r + f * 2, -r * 1.05, r * 0.24, r * 0.3, 0, 0, 7); c.fill(); c.lineWidth = 2; c.stroke(); });
    c.fillStyle = INK; [-0.35, 0.35].forEach(function (d) { c.beginPath(); c.arc(d * r + f * 4, -r * 1.0, r * 0.1, 0, 7); c.fill(); });
    c.lineWidth = 3.4; c.beginPath(); c.moveTo(-r * 0.62, -r * 1.42); c.lineTo(-r * 0.1, -r * 1.22); c.moveTo(r * 0.62, -r * 1.42); c.lineTo(r * 0.1, -r * 1.22); c.stroke();
    var step = Math.sin((t || 0) * 10) * 3; c.fillStyle = shade(color, -0.4); [-0.45, 0.45].forEach(function (d, i) { c.beginPath(); c.ellipse(d * r + (i ? -step : step), -2, r * 0.3, r * 0.17, 0, 0, 7); c.fill(); c.stroke(); }); c.restore(); }

  // ---- worlds
  var SKIES = { day: ['#5fb4ff', '#c6ebff'], sunset: ['#3b2a77', '#ff9a5a'], night: ['#050a24', '#25346b'], snow: ['#9ec8ee', '#f2f9ff'], space: ['#02030d', '#161a40'], grass: ['#78c8ff', '#e4f6ff'], dusk: ['#0b1a3a', '#4a5fa8'] };
  // sky and hills are drawn in SCREEN space (call them before you apply the camera): they read g.cam.x only for how far the parallax has moved.
  function sky(c, g, preset, t) {
    var P = SKIES[preset || 'day'] || SKIES.day, cx = (g.cam && g.cam.x) || 0; c.fillStyle = lin(c, 0, g.H, P[0], P[1]); c.fillRect(0, 0, g.W, g.H);
    if (preset === 'night' || preset === 'space' || preset === 'dusk') { for (var i = 0; i < 70; i++) { var sx = ((i * 137.5 - cx * 0.02) % g.W + g.W) % g.W, sy = (i * 71.3) % (g.H * 0.7), tw = 0.5 + 0.5 * Math.sin((t || 0) * 2 + i); c.fillStyle = 'rgba(255,255,255,' + (0.35 + tw * 0.6) + ')'; c.fillRect(sx, sy, 1.6 + (i % 3) * 0.5, 1.6 + (i % 3) * 0.5); }
      var mx = g.W * 0.8, my = g.H * 0.14, gl = c.createRadialGradient(mx, my, 0, mx, my, 90); gl.addColorStop(0, 'rgba(220,230,255,0.7)'); gl.addColorStop(1, 'rgba(220,230,255,0)'); c.fillStyle = gl; c.fillRect(mx - 90, my - 90, 180, 180); c.fillStyle = '#eef3ff'; c.beginPath(); c.arc(mx, my, 24, 0, 7); c.fill(); }
    else { var sxn = g.W * 0.8, syn = g.H * 0.16, gl2 = c.createRadialGradient(sxn, syn, 0, sxn, syn, 150); gl2.addColorStop(0, preset === 'sunset' ? 'rgba(255,200,120,0.95)' : 'rgba(255,248,200,0.9)'); gl2.addColorStop(1, 'rgba(255,248,200,0)'); c.fillStyle = gl2; c.fillRect(sxn - 150, syn - 150, 300, 300);
      c.fillStyle = preset === 'sunset' ? '#ffd9a0' : '#fff7c2'; c.beginPath(); c.arc(sxn, syn, 34, 0, 7); c.fill();
      for (var k = 0; k < 6; k++) cloud(c, ((k * 260 - cx * (0.08 + k * 0.02)) % (g.W + 300) + g.W + 300) % (g.W + 300) - 100, 60 + (k % 3) * 55, 0.8 + (k % 2) * 0.35, t); }
  }
  // Rolling hills that scroll slower than the camera (parallax), lit from above; base = the y of their crest. They are BACKDROP: whatever the game
  // passes, the crest stays in the upper part of the screen (never below HILLS_LOW of the height, never above HILLS_HIGH) and the colour fades out
  // to nothing under it, so a layer can never become a wall across the play area (an owner's first build, 2026-12-15: stage 2 mountains covered it).
  var HILLS_HIGH = 0.14, HILLS_LOW = 0.58, HILLS_FADE_END = 0.62;
  function hills(c, g, layer, color, base, amp, speed, t) {
    amp = clamp(+amp || 0, 0, g.H * 0.12); var span = amp * 1.4;
    base = clamp(+base || 0, g.H * HILLS_HIGH + span, Math.max(g.H * HILLS_HIGH + span, g.H * HILLS_LOW - span));
    // The colour fades to nothing by an ABSOLUTE height (HILLS_FADE_END of the screen), whatever the crest and amplitude: a flat or sunken layer cannot stay opaque down the screen.
    var cx = ((g.cam && g.cam.x) || 0) * speed, fadeEnd = g.H * HILLS_FADE_END, top = shade(color, 0.16), mid = shade(color, -0.14), a = hex(mid), y0 = Math.min(base - amp, fadeEnd - 2);
    var gr = c.createLinearGradient(0, y0, 0, fadeEnd); gr.addColorStop(0, top); gr.addColorStop(0.5, mid); gr.addColorStop(1, 'rgba(' + Math.round(a[0]) + ',' + Math.round(a[1]) + ',' + Math.round(a[2]) + ',0)');
    c.beginPath(); c.moveTo(-20, fadeEnd);
    for (var x = -20; x <= g.W + 20; x += 16) { var p = x + cx; c.lineTo(x, base + Math.sin(p * 0.006 + layer * 2) * amp + Math.sin(p * 0.015 + layer) * amp * 0.4); }
    c.lineTo(g.W + 20, fadeEnd); c.closePath(); c.fillStyle = gr; c.fill(); }
  function vignette(c, g, strength) { var gr = c.createRadialGradient(g.W / 2, g.H / 2, Math.min(g.W, g.H) * 0.35, g.W / 2, g.H / 2, Math.max(g.W, g.H) * 0.75); gr.addColorStop(0, 'rgba(0,0,0,0)'); gr.addColorStop(1, 'rgba(0,0,0,' + (strength === undefined ? 0.35 : strength) + ')');
    c.fillStyle = gr; c.fillRect(0, 0, g.W, g.H); }
  function lightRay(c, x, y, w, h, a) { var gr = c.createLinearGradient(x, y, x + w, y + h); gr.addColorStop(0, 'rgba(255,255,255,' + (a || 0.12) + ')'); gr.addColorStop(1, 'rgba(255,255,255,0)'); c.fillStyle = gr; c.beginPath(); c.moveTo(x, y); c.lineTo(x + w * 0.5, y); c.lineTo(x + w, y + h); c.lineTo(x + w * 0.3, y + h); c.closePath(); c.fill(); }

  // ---- the ground a side-view game is played on, and the street furniture standing on it
  // A seeded hash of two whole numbers (no random call: the same cell draws the same speckle in every replay).
  function hash2(i, j) { var h = (i * 374761393 + j * 668265263) | 0; h = (h ^ (h >>> 13)) * 1274126177 | 0; return ((h ^ (h >>> 16)) >>> 0) / 4294967296; }
  var FLOORS = { asphalt: ['#4b5160', '#262a35', '#6b7385'], tiles: ['#b9a98e', '#7d6f5a', '#d9ccb2'], wood: ['#a8733f', '#5f3b1d', '#cf9a5b'], grass: ['#5fae45', '#2f6e2c', '#8fd96a'], stone: ['#7a8190', '#444a57', '#a3abbb'] };
  // A painted ground band from y = top to y = bottom (screen space, like sky and hills: call it before the camera transform; it reads g.cam.x to scroll with the world).
  // o: kind 'asphalt' | 'tiles' | 'wood' | 'grass' | 'stone', color (a hex that overrides the base), marks (lane dashes and kerb paint, default true), scroll (1 = with the world).
  // The look: a lit kerb on top with an ink line, rows that grow with depth (a gentle perspective), speckles, stains, cracks and a soft shadow under the kerb. It paints only inside the band.
  function floor(c, g, top, bottom, o) {
    o = o || {}; var P = FLOORS[o.kind || 'asphalt'] || FLOORS.asphalt, kind = FLOORS[o.kind || 'asphalt'] ? (o.kind || 'asphalt') : 'asphalt', base = o.color || P[0], dark = o.color ? shade(o.color, -0.5) : P[1], lite = o.color ? shade(o.color, 0.3) : P[2];
    var H = bottom - top; if (!(H > 4)) return; var cam = ((g.cam && g.cam.x) || 0) * (o.scroll === undefined ? 1 : o.scroll), W = g.W, cell = 240;
    c.save(); c.beginPath(); c.rect(0, top, W, H); c.clip();
    var gr = c.createLinearGradient(0, top, 0, bottom); gr.addColorStop(0, shade(base, 0.12)); gr.addColorStop(0.45, base); gr.addColorStop(1, dark); c.fillStyle = gr; c.fillRect(0, top, W, H);
    // rows that grow with depth: the far rows are tight, the near ones wide
    var rows = Math.max(3, Math.round(H / 34)), ys = [], r; for (r = 0; r <= rows; r++) ys.push(top + H * Math.pow(r / rows, 1.55));
    if (kind === 'tiles' || kind === 'stone' || kind === 'wood') {
      for (r = 0; r < rows; r++) { var y0 = ys[r], y1 = ys[r + 1], rh = y1 - y0, tw = (kind === 'wood' ? 150 : 96) * (1 + r / rows * 0.7), off = (r % 2) * tw / 2 - (cam * (1 + r / rows * 0.25) % tw);
        for (var x = off - tw; x < W + tw; x += tw) { var idx = Math.round((x + cam) / tw) + r * 977, v = hash2(idx, r) - 0.5; c.fillStyle = v > 0 ? 'rgba(255,255,255,' + (v * 0.16) + ')' : 'rgba(0,0,0,' + (-v * 0.2) + ')'; c.fillRect(x, y0, tw, rh);
          c.fillStyle = 'rgba(0,0,0,0.34)'; c.fillRect(x, y0, 2, rh); } }
      c.fillStyle = 'rgba(0,0,0,0.3)'; for (r = 1; r < rows; r++) c.fillRect(0, ys[r] - 1, W, 2.2); }
    else if (kind === 'grass') { for (r = 0; r < rows; r++) { c.fillStyle = r % 2 ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.06)'; c.fillRect(0, ys[r], W, ys[r + 1] - ys[r]); } }
    else { c.fillStyle = 'rgba(0,0,0,0.22)'; for (r = 1; r < rows; r += 2) c.fillRect(0, ys[r], W, 1.6); }      // asphalt: faint road seams across the lanes
    // cells of cam-locked detail: speckle, a stain, a crack
    var c0 = Math.floor(cam / cell) - 1, c1 = Math.ceil((cam + W) / cell) + 1, i, k;
    for (i = c0; i <= c1; i++) { var cx0 = i * cell - cam;
      for (k = 0; k < 14; k++) { var sx = cx0 + hash2(i, k) * cell, sy = top + H * Math.pow(hash2(k, i + 31), 0.8), sz = 1 + hash2(i + 7, k) * 2.4; c.fillStyle = hash2(i, k + 50) > 0.5 ? 'rgba(255,255,255,0.14)' : 'rgba(0,0,0,0.24)'; c.fillRect(sx, sy, sz * 1.5, sz); }
      if (hash2(i, 91) > 0.45) { var px = cx0 + hash2(i, 92) * cell, py = top + H * (0.3 + hash2(i, 93) * 0.6), pr = 26 + hash2(i, 94) * 46; c.save(); c.translate(px, py); c.scale(1, 0.32); var sg = c.createRadialGradient(0, 0, 0, 0, 0, pr); sg.addColorStop(0, 'rgba(0,0,0,0.3)'); sg.addColorStop(1, 'rgba(0,0,0,0)'); c.fillStyle = sg; c.beginPath(); c.arc(0, 0, pr, 0, 7); c.fill(); c.restore(); }
      if (kind !== 'grass' && hash2(i, 61) > 0.55) { var kx = cx0 + hash2(i, 62) * cell, ky = top + H * (0.35 + hash2(i, 63) * 0.5); c.strokeStyle = 'rgba(0,0,0,0.38)'; c.lineWidth = 1.6; c.lineJoin = 'round'; c.beginPath(); c.moveTo(kx, ky); c.lineTo(kx + 14, ky + 5); c.lineTo(kx + 24, ky + 2); c.lineTo(kx + 38, ky + 9); c.moveTo(kx + 14, ky + 5); c.lineTo(kx + 18, ky + 14); c.stroke(); } }
    // paint: broken lane dashes in the middle of the band, one wide stripe near the kerb
    if (o.marks !== false && kind === 'asphalt') { var my = top + H * 0.66, mh = Math.max(3, H * 0.035), dash = 70, gap = 56, st = dash + gap, s0 = Math.floor(cam / st) - 1;
      for (i = s0; i * st - cam < W + st; i++) { var dx = i * st - cam; c.fillStyle = 'rgba(255,214,102,0.88)'; c.fillRect(dx, my, dash, mh); c.fillStyle = 'rgba(0,0,0,0.25)'; c.fillRect(dx, my + mh, dash, 2); }
      c.fillStyle = 'rgba(255,255,255,0.5)'; c.fillRect(0, top + H * 0.2, W, Math.max(2, H * 0.014)); }
    // the kerb: a lit lip, an ink line, then a soft shadow falling on the ground under it
    var kh = Math.min(16, H * 0.1); c.fillStyle = lin(c, top, top + kh, lite, shade(base, -0.05)); c.fillRect(0, top, W, kh);
    c.fillStyle = 'rgba(255,255,255,0.4)'; c.fillRect(0, top, W, 2); c.fillStyle = INK; c.fillRect(0, top + kh, W, 3);
    var sh = c.createLinearGradient(0, top + kh + 3, 0, top + kh + 3 + H * 0.2); sh.addColorStop(0, 'rgba(0,0,0,0.38)'); sh.addColorStop(1, 'rgba(0,0,0,0)'); c.fillStyle = sh; c.fillRect(0, top + kh + 3, W, H * 0.2);
    var vg = c.createLinearGradient(0, bottom - H * 0.25, 0, bottom); vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(0,0,0,0.34)'); c.fillStyle = vg; c.fillRect(0, bottom - H * 0.25, W, H * 0.25);
    c.restore(); }
  // A street lamp standing at (x, yBase) = its foot, h units tall: an ink-outlined pole on a base plate, an arm and a lit head with a warm glow (t animates a faint flicker).
  // Draw it in the world (camera applied) like any scenery; it is decoration, never a thing the player touches.
  function lamp(c, x, yBase, h, t, o) {
    o = o || {}; var pw = Math.max(5, h * 0.05), on = o.on !== false, col = o.color || '#4a5163'; shadow(c, x, yBase, h * 0.16, h * 0.035, 0.3);
    c.save(); c.translate(x, yBase); c.lineJoin = 'round'; c.lineCap = 'round';
    c.fillStyle = lin(c, -h * 0.07, 0, shade(col, 0.2), shade(col, -0.35)); c.beginPath(); c.moveTo(-pw * 1.9, 0); c.lineTo(-pw * 1.3, -h * 0.07); c.lineTo(pw * 1.3, -h * 0.07); c.lineTo(pw * 1.9, 0); c.closePath(); c.fill(); c.lineWidth = 3; c.strokeStyle = INK; c.stroke();
    var pg = c.createLinearGradient(-pw / 2, 0, pw / 2, 0); pg.addColorStop(0, shade(col, 0.3)); pg.addColorStop(0.5, col); pg.addColorStop(1, shade(col, -0.4)); c.fillStyle = pg; c.fillRect(-pw / 2, -h, pw, h * 0.93); c.strokeStyle = INK; c.lineWidth = 3; c.strokeRect(-pw / 2, -h, pw, h * 0.93);
    c.strokeStyle = INK; c.lineWidth = pw * 0.7 + 6; c.beginPath(); c.moveTo(0, -h * 0.98); c.quadraticCurveTo(0, -h * 1.1, pw * 3.2, -h * 1.1); c.stroke(); c.strokeStyle = col; c.lineWidth = pw * 0.7; c.stroke();
    var hx = pw * 3.2, hy = -h * 1.1, fl = 0.92 + 0.08 * Math.sin((t || 0) * 11 + x);
    if (on) { var gl = c.createRadialGradient(hx, hy + 6, 0, hx, hy + 6, h * 0.6); gl.addColorStop(0, 'rgba(255,226,150,' + (0.55 * fl) + ')'); gl.addColorStop(1, 'rgba(255,226,150,0)'); c.globalCompositeOperation = 'lighter'; c.fillStyle = gl; c.fillRect(hx - h * 0.6, hy - h * 0.55, h * 1.2, h * 1.2); c.globalCompositeOperation = 'source-over'; }
    c.fillStyle = shade(col, -0.2); c.beginPath(); c.moveTo(hx - 15, hy); c.lineTo(hx + 15, hy); c.lineTo(hx + 10, hy - 8); c.lineTo(hx - 10, hy - 8); c.closePath(); c.fill(); c.lineWidth = 3; c.strokeStyle = INK; c.stroke();
    c.fillStyle = on ? '#fff3b8' : '#8a90a0'; c.beginPath(); c.ellipse(hx, hy + 4, 11, 5, 0, 0, 7); c.fill(); c.lineWidth = 2.4; c.stroke(); c.restore(); }

  // a picture with a tight box (g.hero() has one) or a whole Image, standing at (x, y) = its feet (o.center: (x, y) is its centre), h units tall, keeping its proportions.
  // Returns true when it drew, false when there was no picture.
  function sprite(c, img, x, y, h, o) {
    if (!img) return false;      // g.hero() is null while the picture loads (or when it could not): draw nothing, the game goes on
    o = o || {}; var bb = img.bbox || { x: 0, y: 0, w: img.naturalWidth || img.width, h: img.naturalHeight || img.height }, s = h / bb.h, w = bb.w * s, face = o.face === -1 ? -1 : 1;
    c.save(); c.translate(x, o.center ? y + h / 2 : y); c.scale(face * (o.sx || 1), o.sy || 1); if (o.rot) c.rotate(o.rot); if (o.shadow !== false && !o.center) shadow(c, 0, 0, w * 0.5, h * 0.06, 0.28);
    c.drawImage(img, bb.x, bb.y, bb.w, bb.h, -w / 2, -h, w, h); c.restore(); return true; }
  // an illustrated background covering the whole screen (cover fit), panning sideways with the camera at `parallax` of its speed
  function backdrop(c, g, img, o) {
    if (!img) return;      // g.stage(i) is null until it loads
    o = o || {}; var iw = img.naturalWidth || img.width, ih = img.naturalHeight || img.height, s = Math.max(g.H / ih, g.W / iw), w = iw * s, h = ih * s;
    var pan = (o.camX !== undefined ? o.camX : (g.cam && g.cam.x) || 0) * (o.parallax === undefined ? 0.2 : o.parallax), x0 = -(((pan % w) + w) % w), y0 = (g.H - h) / 2;
    c.drawImage(img, x0, y0, w, h); if (x0 + w < g.W) c.drawImage(img, x0 + w, y0, w, h); }
  window.StudioArt = {
    floor: floor, lamp: lamp,
    sprite: sprite, backdrop: backdrop, INK: INK, shade: shade, mix: mix, lin: lin, shadow: shadow, ball: ball, character: character, tree: tree, cloud: cloud, coin: coin, star: star, block: block, flag: flag, blob: blob,
                       sky: sky, hills: hills, vignette: vignette, lightRay: lightRay, limb: limb, body: body };
})();
