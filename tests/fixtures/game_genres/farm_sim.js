// Farm sim: plots, crops that grow over days, a market price history for the chart.
Studio.game({
  title: 'farm sim', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.day = 0; s.plots = [{ crop: null, age: 0 }]; s.history = [10]; s.location = 'field'; s.window = { open: 8, close: 18 };
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.day += dt / 10; s.plots.forEach(function (p) { if (p.crop) p.age += dt; });
    if (Math.floor(s.day) > s.history.length) s.history.push(10 + Math.round(g.rand() * 5));
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
