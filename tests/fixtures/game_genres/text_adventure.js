// Branching adventure: rooms, a location per room and a path history to walk back.
Studio.game({
  title: 'text adventure', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.location = 'cave'; s.history = ['cave']; s.rooms = { cave: ['forest'], forest: ['cave', 'lake'], lake: ['forest'] };
  },
  update: function (g, dt, input) {
    var s = g.state;
    var exits = s.rooms[s.location];
    if (input.action) { s.location = exits[0]; s.history.push(s.location); }
    if (input.back && s.history.length > 1) { s.history.pop(); s.location = s.history[s.history.length - 1]; }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
