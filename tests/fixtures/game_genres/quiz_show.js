// Quiz show: questions, a timer and a streak. The answered list is the history of the round.
Studio.game({
  title: 'quiz show', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.history = []; s.q = 0; s.streak = 0; s.window = 6; s.location = { x: 0, y: 0 };
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.window -= dt; if (s.window <= 0) { s.history.push({ q: s.q, ok: false }); s.q++; s.window = 6; s.streak = 0; }
    if (input.action) { s.history.push({ q: s.q, ok: true }); s.q++; s.streak++; s.window = 6; }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
