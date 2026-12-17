// Platformer: a camera window follows the hero; the ground cache holds the visible tiles.
Studio.game({
  title: 'platform run', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.window = { x: 0, w: g.W }; s.cache = {}; s.hero = { x: 40, y: 0, vx: 0, vy: 0 }; s.history = [];
  },
  update: function (g, dt, input) {
    var s = g.state;
    var h = s.hero; h.vx = input.x * 160; h.x += h.vx * dt; s.window.x = h.x - g.W / 2;
    var key = Math.floor(h.x / 64); if (!s.cache[key]) s.cache[key] = { solid: key % 5 !== 0 };
    s.history.push(h.x); if (s.history.length > 120) s.history.shift();
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
