// Roguelike with small classes: an enemy base class with this.field in its methods and a clone() that makes another one.
Studio.game({
  title: 'class based enemies', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    function Enemy(x) { this.x = x; this.hp = 2; } Enemy.prototype.clone = function () { return new Enemy(this.x + 10); };
    s.proto = new Enemy(0); s.list = [s.proto]; s.history = [];
  },
  update: function (g, dt, input) {
    var s = g.state;
    if (input.action) { s.list.push(s.list[s.list.length - 1].clone()); s.history.push(s.list.length); }
    for (var i = s.list.length; i-- > 0;) { s.list[i].x += dt * 10; }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
