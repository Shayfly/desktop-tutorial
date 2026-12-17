// Shooter: waves of enemies, a pool of bullets and a self-reference for the ship object.
Studio.game({
  title: 'space shooter', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    var ship = { x: g.W / 2, y: g.H - 60, hp: 3 }; s.ship = ship; s.bullets = []; s.pool = []; s.history = [];
  },
  update: function (g, dt, input) {
    var s = g.state;
    var self = s.ship; self.x = g.clamp(self.x + input.x * 240 * dt, 20, g.W - 20);
    if (input.action) s.bullets.push({ x: self.x, y: self.y, vy: -420 });
    for (var i = s.bullets.length; i-- > 0;) { s.bullets[i].y += s.bullets[i].vy * dt; if (s.bullets[i].y < 0) s.bullets.splice(i, 1); }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
