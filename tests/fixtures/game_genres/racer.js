// Top-down racer: a ghost lap replays the history of the best run; laps and checkpoints.
Studio.game({
  title: 'racer', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.car = { x: 0, y: 0, a: 0, v: 0 }; s.history = []; s.ghost = []; s.location = 0; s.top = 0; s.parent = null;
  },
  update: function (g, dt, input) {
    var s = g.state;
    var c = s.car; c.a += input.x * dt * 2; c.v = Math.min(220, c.v + dt * 80); c.x += Math.cos(c.a) * c.v * dt; c.y += Math.sin(c.a) * c.v * dt;
    s.history.push({ x: c.x, y: c.y }); s.top = Math.max(s.top, c.v); s.location = Math.floor(c.x / 100);
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
