// Card battle: a deck, a hand and a discard pile; the discard pile is the history of played cards.
Studio.game({
  title: 'card battle', lang: 'en', seed: 3,
  texts: { start: 'Tap to play it now', win: 'You win', lose: 'Try again' },
  controls: { pointer: 'tap', buttons: [{ name: 'action', label: 'Go', aria: 'go' }], move: 'lr' }, theme: { bg: '#101820', text: '#ffffff', accent: '#ffd166' },
  init: function (g) {
    var s = g.state;
    s.deck = [1, 2, 3, 4, 5, 6, 7, 8]; s.hand = []; s.history = []; s.location = 'hand'; s.parent = { name: 'table' };
  },
  update: function (g, dt, input) {
    var s = g.state;
    if (s.hand.length < 3 && s.deck.length) s.hand.push(s.deck.shift());
    if (input.action && s.hand.length) { s.history.push(s.hand.shift()); }
  },
  draw: function (g, c) {
    var s = g.state; c.fillStyle = '#101820'; c.fillRect(0, 0, g.W, g.H); g.gfx.text(c, String(g.score || 0), g.W / 2, 40, { size: 28, color: '#fff', align: 'center' });
  }
});
