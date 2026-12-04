// Sparks where something happened (game plan G0). They draw from the effects' own random source (fxRnd), never from the
// simulation's random source: how many sparks fly can never change the game. `density` multiplies every burst; the replay test
// doubles it and requires the same state hash.
var FX_SEED = ((DEF.seed >>> 0) ^ 0x5EED5EED) >>> 0;
var fxRnd = makeRng(FX_SEED), sparks = [], density = 1, spawned = 0;
var BY_REASON = { coin: ['item', 8], stomp: ['enemy', 12], flag: ['item', 20], kill: ['enemy', 10] };
function spray(x, y, color, n) {
  n = Math.round(n * density); spawned += n;
  for (var i = 0; i < n; i++) sparks.push({ x: x, y: y, vx: (fxRnd() - 0.5) * 360, vy: (fxRnd() - 0.8) * 360, t: 0.6, c: color });
}
addLayer({
  name: 'effects',
  event: function (ev) {
    var d = ev.data;
    if (ev.type === 'start') { fxRnd = makeRng(FX_SEED); sparks = []; spawned = 0; }
    else if (ev.type === 'score' && BY_REASON[d.reason]) spray(d.x, d.y, P[BY_REASON[d.reason][0]], BY_REASON[d.reason][1]);
    else if (ev.type === 'hit') spray(d.x, d.y, P.enemy, 14);
    else if (ev.type === 'clear') spray(d.x, d.y, P.item, 3);
  },
  update: function (dt) {
    sparks.forEach(function (f) { f.x += f.vx * dt; f.y += f.vy * dt; f.vy += 900 * dt; f.t -= dt; });
    sparks = sparks.filter(function (f) { return f.t > 0; });
  },
  drawWorld: function () {
    sparks.forEach(function (f) { ctx.globalAlpha = Math.max(0, f.t / 0.6); ctx.fillStyle = f.c; ctx.fillRect(f.x - 3, f.y - 3, 6, 6); });
    ctx.globalAlpha = 1;
  },
  set: function (o) {
    Object.keys(o).forEach(function (k) { if (k !== 'density') throw new Error('game: effects has no setting ' + k); });
    if (typeof o.density !== 'number' || !(o.density >= 0 && o.density <= 4)) throw new Error('game: effects density must be 0 to 4');
    density = o.density;
  },
  info: function () { return { density: density, spawned: spawned, live: sparks.length }; }
});
