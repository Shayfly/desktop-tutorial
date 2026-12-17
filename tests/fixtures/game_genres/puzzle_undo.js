// Sliding puzzle with an undo stack: every move is pushed on g.state.history and popped by undo.
Studio.game({
  title: 'puzzle undo', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.board = [1, 2, 3, 4, 5, 6, 7, 0, 8]; s.history = []; s.moves = 0; s.window = { from: 0, to: 9 };
  },
  update: function (g, dt, input) {
    var s = g.state;
    if (input.action && s.history.length) { s.board = s.history.pop(); s.moves--; }
    if (input.pointer.justDown) { s.history.push(s.board.slice()); s.moves++; }
    for (var i = s.board.length; i-- > 0;) { if (s.board[i] === i + 1) s.window.from = i; }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
