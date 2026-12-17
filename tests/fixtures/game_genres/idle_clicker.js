// Idle clicker: a bakery that earns while away; the cache keeps the last computed rate.
Studio.game({
  title: 'idle clicker', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.cookies = 0; s.rate = 1; s.cache = { rate: 1, at: 0 }; s.history = []; s.window = 60;
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.cookies += s.rate * dt; if (input.action) s.cookies += 1;
    if (g.time - s.cache.at > 1) { s.cache = { rate: s.rate, at: g.time }; s.history.push(s.cookies); }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
