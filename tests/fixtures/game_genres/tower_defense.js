// Tower defense: a path of waypoints, towers with a range and enemies walking along the path.
Studio.game({
  title: 'tower defense', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.path = [{ x: 0, y: 100 }, { x: 300, y: 100 }]; s.enemies = []; s.towers = []; s.history = []; s.window = { wave: 1 }; s.location = null;
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.enemies.forEach(function (e) { e.x += 40 * dt; });
    for (var i = s.enemies.length; i-- > 0;) { if (s.enemies[i].x > 300) { s.history.push('leak'); s.enemies.splice(i, 1); } }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
