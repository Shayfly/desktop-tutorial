// Rhythm game: notes scroll down, a hit window of 0.12 seconds, a history of judgements for the accuracy bar.
Studio.game({
  title: 'rhythm', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.notes = [1, 2, 3, 4, 5, 6]; s.window = 0.12; s.history = []; s.combo = 0; s.t = 0;
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.t += dt; var next = s.notes[0];
    if (input.action && next !== undefined) { var ok = Math.abs(s.t - next) <= s.window; s.history.push(ok); s.combo = ok ? s.combo + 1 : 0; s.notes.shift(); }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
