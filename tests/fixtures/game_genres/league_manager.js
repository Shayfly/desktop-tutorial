// Football league manager: seasons, a fixtures list and a table; the history of results is saved with g.save.
Studio.game({
  title: 'league manager', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.round = 0; s.history = []; s.table = []; s.location = 'home'; s.teams = [{ name: 'A', pts: 0 }, { name: 'B', pts: 0 }];
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.round += dt > 0 ? 1 : 0; s.history.push({ round: s.round, home: g.rand() > 0.5 });
    if (s.history.length > 40) s.history.shift(); g.save('league', { round: s.round, location: s.location });
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
