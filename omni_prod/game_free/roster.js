/* The choosing screen of a fighting game (the owner 2026-12-23: at least 8 fighters, and the player picks one in a menu, like Mortal Kombat or Street Fighter).
 *
 * Only a page whose art has a roster carries this file (assemble.ROSTER_BLOCK). g.roster(list, {onFight}) in init gives an object with three parts of a tournament that are the same in every
 * fighting game: choose a fighter (touch: tap a card, tap it again or the button; keyboard: arrows and space), a "versus" screen, and the ladder: every other fighter in the order of the list,
 * the last one is the champion. The fight itself is the game's. Everything seen of a fighter is Google's picture or Google's video frames; this file draws only frames, names and the button.
 */
(function (root) {
  'use strict';
  var WORDS = {
    he: { choose: 'בחרו לוחם', fight: 'לקרב!', versus: 'נגד', match: 'קרב', champion: 'האלוף', loading: 'טוען' },
    ar: { choose: 'اختر مقاتلك', fight: 'إلى القتال!', versus: 'ضد', match: 'نزال', champion: 'البطل', loading: 'جارٍ التحميل' },
    en: { choose: 'Choose your fighter', fight: 'Fight!', versus: 'VS', match: 'Fight', champion: 'The champion', loading: 'Loading' } };
  var VERSUS_SECONDS = 2, LOAD_WAIT_SECONDS = 8, NAME_MAX = 14;

  function short(name) { var c = Array.from(name); return c.length <= NAME_MAX ? name : c.slice(0, NAME_MAX - 1).join('').trim() + '\u2026'; }          // a long name is cut on its card; it does not stop the game

  // k: what the kit lends (studio.js): { all: the roles of the art's roster, gone: the fighters whose picture did not come, fail, want(role, motions or null), ready(role), frozen(), picture(role), stages, quiet(fn) }
  function make(g, k, list, o) {
    if (!Array.isArray(list) || list.length < 2) k.fail('g.roster(list, {onFight}): list is every fighter of the game, [{role, name}, ...]');
    var seen = {};
    var men = list.map(function (f) {
      if (!f || typeof f.role !== 'string' || typeof f.name !== 'string' || !f.name.trim()) k.fail('g.roster: a fighter is {role, name}, the name 1 to ' + NAME_MAX + ' characters');
      if (seen[f.role]) k.fail('g.roster names the fighter ' + f.role + ' twice');
      seen[f.role] = 1; return { role: f.role, name: short(f.name.trim()) }; });
    var missing = k.all.filter(function (r) { return !seen[r]; }), strange = men.filter(function (f) { return k.all.indexOf(f.role) < 0 && k.gone.indexOf(f.role) < 0; }).map(function (f) { return f.role; });
    if (missing.length) k.fail('g.roster: every fighter of the game is on the choosing screen; missing: ' + missing.join(', '));
    if (strange.length) k.fail('g.roster: no such fighter: ' + strange.join(', '));
    men = men.filter(function (f) { return k.gone.indexOf(f.role) < 0; });      // a fighter without a picture is not a card and not an opponent
    if (men.length < 2) k.fail('g.roster: fewer than two fighters have a picture');
    if (!o || typeof o.onFight !== 'function') k.fail('g.roster(list, {onFight: function (match) {}}): onFight sets up a fight');
    var W = WORDS[g.lang], cols = 4, rows = Math.ceil(men.length / cols), at = 0, phase = 'choose', t = 0, me = null, ladder = [], number = 0, was = { x: 0, y: 0 };
    var cursor = { x: 0, y: 0 }, R = { match: null, used: 0 };
    function px(n) { return n / (g.scale || 1); }                       // n screen pixels in world units: a finger needs the same size on every screen
    function layout() {
      var top = g.safe.top + 4, bottom = g.H - g.safe.bottom - 6, wide = g.W >= g.H, title = Math.max(24, px(18)), gap = Math.max(8, px(6)), m = Math.max(12, px(10)), btn = Math.max(46, px(g.safe.left ? 48 : 46));
      var l = Math.max(0, (g.safe.left || 0) - m), W0 = g.W - l - Math.max(0, (g.safe.right || 0) - m);      // a phone held sideways with phone play: the stick and the buttons stand in the two lower corners, the cards between them
      var y = top + title * 1.3, h = Math.max(px(150), bottom - y),      // never negative: turned upright, the controls cover most of a world that waits sideways behind the request to turn back
          side = wide ? { x: l + m, y: y, w: W0 * 0.3 - m, h: h } : { x: l + m, y: y, w: W0 - 2 * m, h: h * 0.46 };
      var grid = wide ? { x: l + W0 * 0.3 + gap, y: y, w: W0 * 0.7 - gap - m, h: h } : { x: l + m, y: y + side.h + gap, w: W0 - 2 * m, h: h - side.h - gap };
      if (wide && g.safe.left && (grid.w - gap * (cols - 1)) / cols < px(48)) {      // the narrowest phones: the cards take the whole width and only the button stands under them, so a finger fits on each
        gap = px(4); side = { x: l + m, y: y + h - btn, w: W0 - 2 * m, h: btn }; grid = { x: l + m, y: y, w: W0 - 2 * m, h: h - btn - gap }; }
      var cw = (grid.w - gap * (cols - 1)) / cols, ch = (grid.h - gap * (rows - 1)) / rows;
      var cards = men.map(function (f, i) { return { x: grid.x + (i % cols) * (cw + gap), y: grid.y + Math.floor(i / cols) * (ch + gap), w: cw, h: ch }; });
      var bw = Math.min(side.w, 240), b = wide ? { x: side.x + (side.w - bw) / 2, y: side.y + side.h - btn, w: bw, h: btn } : { x: side.x + side.w - bw * 0.75, y: side.y + side.h - btn, w: bw * 0.75, h: btn };
      return { title: { y: top + title * 0.65, size: title }, side: side, cards: cards, button: b, gap: gap }; }
    function inside(p, r) { return p.x >= r.x && p.x <= r.x + r.w && p.y >= r.y && p.y <= r.y + r.h; }
    function place() { var c = layout().cards[at]; cursor.x = c.x + c.w / 2; cursor.y = c.y + c.h / 2; }
    function go(i) { if (i !== at) { at = i; g.sound.play('click'); } place(); }
    function step(d, n, i) { return ((i + d) % n + n) % n; }
    function byKeys(input) {
      var x = (input.right ? 1 : 0) - (input.left ? 1 : 0), y = (input.down ? 1 : 0) - (input.up ? 1 : 0), dx = x !== was.x ? x : 0, dy = y !== was.y ? y : 0;
      was.x = x; was.y = y;
      if (dx) go(step(dx, men.length, at));                              // left and right walk through ALL the fighters, row after row: a game with no up and down reaches each of them
      if (dy && rows > 1) go(Math.min(men.length - 1, step(dy, rows, Math.floor(at / cols)) * cols + at % cols)); }
    function meet() {                                                    // the next fight of the ladder: its two fighters are loaded while the "versus" screen is on
      var rival = ladder[number - 1], n = Math.max(1, k.stages);
      R.match = { player: me.role, rival: rival.role, playerName: me.name, rivalName: rival.name, number: number, total: ladder.length, champion: number === ladder.length,
                  arena: ladder.length < 2 ? n - 1 : Math.floor((number - 1) * (n - 1) / (ladder.length - 1)) };
      phase = 'versus'; t = 0; k.still(); k.want(me.role, null); k.want(rival.role, null); }
    function choose() { me = men[at]; ladder = men.filter(function (f) { return f !== me; }); number = 1; g.sound.play('powerup'); meet(); }
    R.update = function (dt, input) {
      R.used += 1;
      if (phase === 'fight') return false;
      k.still(); t += dt; g.play = { x: 0, y: g.safe.top, w: g.W, h: g.H - g.safe.top - g.safe.bottom };      // while this screen is on it is what is played; the game declares its own arena in the fight
      if (phase === 'choose') {
        byKeys(input); var P = input.pointer, L = layout(), pressed = input.pressed('action');
        if (P.justDown) { if (inside(P, L.button)) pressed = true; else L.cards.forEach(function (c, i) { if (inside(P, c)) { if (i === at && t > 0.3) pressed = true; else go(i); } }); }
        if (pressed) choose();
        return true; }
      // "versus": two seconds, and on a real screen until both fighters are loaded, at most LOAD_WAIT_SECONDS (they then stand as pictures until their videos arrive). While the probe replays the game
      // (frozen) the time alone decides, so two replays are the same.
      if (t < VERSUS_SECONDS || (!k.frozen() && t < LOAD_WAIT_SECONDS && !(k.ready(R.match.player) && k.ready(R.match.rival)))) return true;
      phase = 'fight'; o.onFight(R.match); return false; };
    R.skip = function () { if (phase === 'choose') choose(); if (phase === 'versus') t = VERSUS_SECONDS; };      // the probe only (studio.js toTheFight)
    R.won = function () {
      if (phase !== 'fight') return;
      if (number >= ladder.length) { g.win(); return; }
      number += 1; meet(); };

    // ---- drawing
    function text(c, s, x, y, size, max, color) {
      size = Math.max(size, px(14)); c.save(); c.font = '700 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif'; var w = c.measureText(s).width; c.restore();
      g.gfx.text(c, s, x, y, { size: max && w > max ? Math.max(px(11), size * max / w) : size, color: color || g.theme.text }); }
    function ground(c) {
      var im = g.stage(R.match ? R.match.arena : 0); if (im) root.StudioArt.backdrop(c, g, im, {});
      c.save(); c.fillStyle = im ? 'rgba(4,7,18,0.66)' : g.theme.bg; c.fillRect(0, 0, g.W, g.H); c.restore(); }
    function still(c, role, r) {                                         // the fighter's own picture, whole, inside the box
      var im = k.picture(role); if (!im) return; var b = im.bbox || { w: im.naturalWidth || im.width, h: im.naturalHeight || im.height };
      root.StudioArt.sprite(c, im, r.x + r.w / 2, r.y + r.h, Math.min(r.h, r.w * b.h / b.w), { shadow: false }); }
    function moving(c, role, x, y, h, face) { g.drawSprite(c, g.poseRole(role, 'idle', g.time), x, y, h, { face: face, shadow: false }, null); }
    function drawChoose(c) {
      var L = layout(); text(c, W.choose, g.W / 2, L.title.y, L.title.size, g.W * 0.9);
      L.cards.forEach(function (r, i) {
        var on = i === at, band = Math.max(20, px(17));
        g.gfx.rrect(c, r.x, r.y, r.w, r.h, 12); c.fillStyle = on ? 'rgba(255,255,255,0.2)' : 'rgba(255,255,255,0.08)'; c.fill();
        c.lineWidth = on ? Math.max(4, px(3)) : 1; c.strokeStyle = on ? g.theme.accent : 'rgba(255,255,255,0.25)'; c.stroke();
        still(c, men[i].role, { x: r.x + 6, y: r.y + 5, w: r.w - 12, h: Math.max(1, r.h - band - 7) });
        text(c, men[i].name, r.x + r.w / 2, r.y + r.h - band / 2 - 1, band * 0.72, r.w - 8, on ? g.theme.accent : null); });
      var s = L.side, b = L.button, name = Math.max(26, px(20)), wide = g.W >= g.H, h = (wide ? s.h - b.h : s.h) - name * 1.5;
      if (h > 0) moving(c, men[at].role, wide ? s.x + s.w / 2 : s.x + s.w * 0.32, s.y + h, h * 0.96, 1);
      if (h > 0) text(c, men[at].name, wide ? s.x + s.w / 2 : s.x + s.w * 0.32, s.y + h + name * 0.75, name, s.w * (wide ? 1 : 0.6), g.theme.accent);
      g.gfx.rrect(c, b.x, b.y, b.w, b.h, 14); c.fillStyle = g.theme.accent; c.fill();
      g.gfx.text(c, W.fight, b.x + b.w / 2, b.y + b.h / 2, { size: Math.max(22, px(18)), color: '#0b1020', stroke: false }); }
    function drawVersus(c) {
      var m = R.match, top = g.safe.top + 6, h = g.H - g.safe.bottom - top, wide = g.W >= g.H, tall = Math.min(h * 0.62, g.W * (wide ? 0.4 : 0.62)), y = top + h * 0.8, size = Math.max(28, px(22));
      text(c, m.champion ? W.champion : W.match + ' ' + root.Studio.counter(m.number, m.total), g.W / 2, top + size * 0.7, size, g.W * 0.9, g.theme.accent);
      moving(c, m.player, g.W * 0.25, y, tall, 1); moving(c, m.rival, g.W * 0.75, y, tall, -1);
      text(c, W.versus, g.W / 2, y - tall * 0.5, size * 1.8, 0, g.theme.accent);
      text(c, m.playerName, g.W * 0.25, y + size, size, g.W * 0.44); text(c, m.rivalName, g.W * 0.75, y + size, size, g.W * 0.44);
      if (t >= VERSUS_SECONDS) text(c, W.loading, g.W / 2, y + size * 2.2, size * 0.8, g.W * 0.8); }
    R.draw = function (c) {
      if (phase === 'fight') return false;
      k.quiet(function () { ground(c); if (phase === 'choose') drawChoose(c); else drawVersus(c); });
      return true; };
    R.state = function () { return { phase: phase, at: men[at].role, fighters: men.length, match: R.match, boxes: layout().cards.concat([layout().button]) }; };      // boxes: where a finger chooses, in world units
    place(); g.track(cursor); k.want(men[at].role, ['idle']);
    return R; }
  root.StudioRoster = { make: make };
})(window);
