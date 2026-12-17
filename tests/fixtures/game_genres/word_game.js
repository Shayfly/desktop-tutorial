// Word game: letters on a rack, a dictionary lookup and a list of found words.
Studio.game({
  title: 'word game', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.rack = ['a', 'b', 'c', 'd']; s.found = []; s.history = []; s.cache = {}; s.window = 90; s.stats = { history: [], window: 90, location: 'rack' };
  },
  update: function (g, dt, input) {
    var s = g.state;
    s.window -= dt; var word = s.rack.join('');
    if (input.action) { if (!s.cache[word]) s.cache[word] = true; s.history.push(word); s.found.push(word); }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
