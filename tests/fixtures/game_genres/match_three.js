// Match three: a grid, swaps, cascades; a move history for the hint button.
Studio.game({
  title: 'match three', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.grid = []; for (var i = 0; i < 36; i++) s.grid.push(Math.floor(g.rand() * 5)); s.history = []; s.window = 3; s.cache = {};
  },
  update: function (g, dt, input) {
    var s = g.state;
    if (input.pointer.justDown) { s.history.push(s.grid.slice()); var k = s.history.length % 36; s.cache[k] = s.grid[k]; }
    for (var j = s.grid.length; j-- > 0;) { if (s.grid[j] === s.grid[j + 1]) s.window = 3; }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
