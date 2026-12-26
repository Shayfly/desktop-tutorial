"""What a game whose pictures are Google's still draws with code: a world (an arena, a pitch, a sky, a floor) or a character put together from shapes.

The owner, 2026-12-25: "כל משחק שממופה בקוד, מבחינת דמויות, זירות, מגרשים, עולמות, הכל בציור ולא בקוד". The probe's own warning (probe.py, world_drawn_in_code) counts one kind of
call, a large fillRect. This looks at the picture itself: while the game's own draw() runs, every call that paints is written down, and when it ends they are painted again on a small
hidden canvas on which a PICTURE erases and CODE leaves its paint. What is left is what the player sees of the drawing in code, whatever it was made of: rectangles, paths, arcs,
gradients, many small shapes, a drawing made off the screen first. The game, the kit and the page are not changed by it: the script is put in the page by the browser, in this pass only.

  * WORLD: one connected painted area of at least WORLD_SHARE of the screen that spans half of its width or height, or a scenery call of the kit's art library that is seen.
  * CHARACTER: Studio.art.character, or at least FIGURE_CALLS shapes of FIGURE_COLOURS colours that touch each other, of a character's size, not lying on a picture.
  * SURE, the only thing that is ever sent back: a world that is opaque, not black, fills its frame, reaches both sides of the screen and its top or its bottom, covers SURE_SHARE, is no
    board of large equal squares and no panel with letters, and was painted before the first picture of a character (what is painted later lies over the game: an inventory, a fog, touch
    zones); a character of the library, or, while no picture of a character is on the screen, shapes that stand upright (SURE_TALL), are not mostly circles and do not all lie inside one of them.
    Everything else that is found is kept with sure=False: a chess board, a dialog, a map, a dark cave, a fireball, a car, and so is a man of shapes beside a hero that is a picture. It is written in the evidence and never repaired.
  * Either must be seen in at least HALF of the moments looked at, so a flash, an explosion or a splash is none.
  * NOT counted: letters, a panel or a button (a shape with letters on it), a bar with letters at the top edge, everything see-through (a shadow, a glow, a night tint), what the kit
    draws after draw() (particles, the score), a ball, a coin, a star or a flag of the library, and drawUI.
  * BESIDE THE HERO, `beside`: a man of shapes beside a hero that is a picture is never sure from his shape. What tells him from a sword or a flag is the picture that is MISSING: the game has
    a picture of an enemy, a boss or a person (PEOPLE) that was not drawn once in the whole play, while an upright figure of shapes of the hero's size (BESIDE_LOW to BESIDE_HIGH of his height)
    was there in half of the moments, moved on the screen and in the world, and moved away from the hero by more than the hero's height. This is RECORDED only (drawn_return.would_return): nothing
    is sent back for it. Known wrong: a boss who comes later than this play while something else of that size moves; a flag in a game that moves its world without g.cam. Known
    missed: a fighter for whom no picture was made, one who stands still, one drawn as one path.
  * ONE SHAPE, `single`: one path, one Path2D or one drawing made off the screen (OffscreenCanvas, an ImageBitmap of it), of a character's size and with no picture under it. It may be a character
    and it may be a rock: this measure cannot tell, so it is never sent back for a repair, and a game that has one is never said to be clean.
  * STILL WRONG, known: a hoop or a chest that stands upright in a game with no picture of a character on the screen, and a tray or a bar without letters on the bar itself that is painted before the characters,
    can be called sure.
  * BLIND, and said in the result as `pieces`: separate pieces that do not touch (platforms, bricks). Not seen at all: a part of the game that this short play never reaches, a
    character that touches a crowd drawn in code, letters used as a picture.

Used by drawn_return.py only (OMNI_GAME_DRAWN_RETURN). Tests: tests/test_game_free_drawn_browser.py."""
from __future__ import annotations

import json
from pathlib import Path

from .probe import DESKTOP, _bot, _chromium, _launch, serve_dir

RESULT = 'OMNI_FREE_GAME_DRAWN '
SECONDS, EVERY = 45, 30                # of play, and a look every EVERY steps (60 a second)
MIN_LOOKS = 6                          # fewer moments than this say nothing
PEOPLE = ('hero', 'enemy', 'boss', 'npc')          # game_moves.PEOPLE_KINDS; written here because this file runs alone in the sandbox
OP_MS = 60_000                         # one page operation

SCRIPT = r"""(function () {
  var WORLD_SHARE = 0.08, SPAN = 0.5, SEEN = 178, SW = 320, HALF = 0.5;
  var LONE_STEPS = 6, FIGURE_CALLS = 5, FIGURE_COLOURS = 3, FIGURE_LOW = 0.08, FIGURE_HIGH = 0.92, FIGURE_WIDE = 0.4, FIGURE_FLAT = 2.2, PIECE = 0.08, NEAR = 8;
  var SURE_SHARE = 0.15, SURE_EDGE = 0.05, SURE_FULL = 0.5, SURE_ALPHA = 0.99, SURE_DARK = 48, CELL = 0.03, SURE_TALL = 1.6, ROUND = 0.6;
  var BESIDE_LOW = 0.6, BESIDE_HIGH = 1.6, MOVES = 0.05;
  var SCENERY = { sky: 1, hills: 1, tree: 1, cloud: 1, block: 1 }, PERSON = { character: 1, blob: 1 }, THING = { ball: 1, coin: 1, star: 1, flag: 1 };
  var X = CanvasRenderingContext2D.prototype, raw = {}, on = false, main = null, base = null, ops = [], path = null, lib = '', call = 0, looks = [];
  var gradients = new WeakMap(), pictures = new WeakSet(), plain = { 'source-over': 1, 'source-atop': 1 };
  function fresh() { return { list: [], x0: 1e9, y0: 1e9, x1: -1e9, y1: -1e9 }; }
  function grow(b, m, x, y) { var px = m.a * x + m.c * y + m.e, py = m.b * x + m.d * y + m.f; if (!isFinite(px + py)) return; b.x0 = Math.min(b.x0, px); b.x1 = Math.max(b.x1, px); b.y0 = Math.min(b.y0, py); b.y1 = Math.max(b.y1, py); }
  function around(b, m, x, y, w, h) { grow(b, m, x, y); grow(b, m, x + w, y); grow(b, m, x, y + h); grow(b, m, x + w, y + h); }
  function alpha(style) { var a = /^rgba\(.*,\s*([\d.]+)\)$/.exec(style); return a ? +a[1] : 1; }
  function dark(s) { var h = /^#(..)(..)(..)$/.exec(s), v = h ? h.slice(1).map(function (x) { return parseInt(x, 16); }) : (/^rgba\((.*)\)$/.exec(s) || ['', '255'])[1].split(',').slice(0, 3).map(Number); return Math.max.apply(null, v) <= SURE_DARK; }
  function mine(c) { return on && c === main; }
  // a picture: a file the page carries, its video, or a canvas the kit cut from one (a game cannot make a canvas: guard.py). An OffscreenCanvas is the game's own drawing.
  function isPicture(im) { return im instanceof HTMLImageElement || im instanceof HTMLVideoElement || im instanceof HTMLCanvasElement && im !== main.canvas; }
  function paint(c, name, args, kind, box, stroke) {
    var style = stroke ? c.strokeStyle : c.fillStyle, text = typeof style === 'string', g = text ? null : gradients.get(style);
    if (kind === 'add' && !text && pictures.has(style)) kind = 'erase';
    var op = { k: kind, n: name, a: args, m: c.getTransform(), al: c.globalAlpha, co: c.globalCompositeOperation, fs: c.fillStyle, ss: c.strokeStyle, lw: c.lineWidth, lc: c.lineCap, lj: c.lineJoin,
               dash: stroke ? c.getLineDash() : null, x0: Math.max(0, box.x0), y0: Math.max(0, box.y0), x1: Math.min(c.canvas.width, box.x1), y1: Math.min(c.canvas.height, box.y1), lib: lib, call: call,
               path: name === 'fill' || name === 'stroke' ? { list: path.list, n: path.list.length } : null, colour: text ? style : g ? g.first : 'pattern' };
    op.solid = kind === 'add' && !!plain[op.co] && op.al * (text ? alpha(style) : g ? (g.round && g.least < 0.35 ? 0 : g.most) : 1) >= 0.7;          // a round gradient that fades out is a glow or a vignette
    op.clear = op.al * (text ? alpha(style) : g ? g.least : 1) < SURE_ALPHA; op.dark = name !== 'drawImage' && dark(op.colour);
    if (kind === 'add' && !op.solid) return;          // the picture under it is still seen through it
    ops.push(op); }
  function wrap(name, before) { raw[name] = X[name]; if (!raw[name]) return; X[name] = function () { if (mine(this)) before(this, arguments); return raw[name].apply(this, arguments); }; }
  wrap('beginPath', function () { path = fresh(); });
  ['moveTo', 'lineTo', 'arc', 'arcTo', 'ellipse', 'rect', 'roundRect', 'bezierCurveTo', 'quadraticCurveTo', 'closePath'].forEach(function (n) { wrap(n, function (c, a) {
    var m = c.getTransform(); path.list.push([n, m, a]);
    if (n === 'arc') around(path, m, a[0] - a[2], a[1] - a[2], a[2] * 2, a[2] * 2); else if (n === 'ellipse') { var r = Math.max(a[2], a[3]); around(path, m, a[0] - r, a[1] - r, r * 2, r * 2); }
    else if (n === 'rect' || n === 'roundRect') around(path, m, a[0], a[1], a[2], a[3]); else if (n === 'arcTo') { grow(path, m, a[0], a[1]); grow(path, m, a[2], a[3]); }
    else for (var i = 0; i + 1 < a.length; i += 2) grow(path, m, a[i], a[i + 1]); }); });
  function whole(c) { return { x0: 0, y0: 0, x1: c.canvas.width, y1: c.canvas.height }; }
  function wide(c, box) { var m = c.getTransform(), w = c.lineWidth * Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)) / 2; return { x0: box.x0 - w, y0: box.y0 - w, x1: box.x1 + w, y1: box.y1 + w }; }
  function rect(c, a) { var b = fresh(); around(b, c.getTransform(), a[0], a[1], a[2], a[3]); return b; }
  wrap('fill', function (c, a) { paint(c, 'fill', a, 'add', a[0] instanceof Path2D ? whole(c) : path); });
  wrap('stroke', function (c, a) { paint(c, 'stroke', a, 'add', wide(c, a[0] instanceof Path2D ? whole(c) : path), true); });
  wrap('fillRect', function (c, a) { paint(c, 'fillRect', a, 'add', rect(c, a)); });
  wrap('strokeRect', function (c, a) { paint(c, 'strokeRect', a, 'add', wide(c, rect(c, a)), true); });
  wrap('clearRect', function (c, a) { paint(c, 'clearRect', a, 'erase', rect(c, a)); });
  wrap('drawImage', function (c, a) { if (a[0] === c.canvas) return; var im = a[0], n = a.length, w = im.videoWidth || im.naturalWidth || im.width, h = im.videoHeight || im.naturalHeight || im.height;
    paint(c, 'drawImage', a, isPicture(im) ? 'erase' : 'add', rect(c, n >= 9 ? [a[5], a[6], a[7], a[8]] : n >= 5 ? [a[1], a[2], a[3], a[4]] : [a[1], a[2], w, h])); });
  ['save', 'restore', 'clip'].forEach(function (n) { wrap(n, function (c, a) { ops.push({ k: n, a: a, m: c.getTransform(), path: { list: path.list, n: path.list.length } }); }); });
  wrap('fillText', function (c, a) { if (String(a[0]).trim()) { var p = fresh(); grow(p, c.getTransform(), a[1], a[2]); ops.push({ k: 'text', x: p.x0, y: p.y0 }); } });
  ['createLinearGradient', 'createRadialGradient', 'createConicGradient'].forEach(function (n) { raw[n] = X[n]; if (raw[n]) X[n] = function () { var g = raw[n].apply(this, arguments); gradients.set(g, { most: 0, least: 1, first: null, round: n === 'createRadialGradient' }); return g; }; });
  var addStop = CanvasGradient.prototype.addColorStop, reader = document.createElement('canvas').getContext('2d');
  CanvasGradient.prototype.addColorStop = function (at, colour) { addStop.call(this, at, colour); var g = gradients.get(this); if (g) { reader.fillStyle = '#000'; reader.fillStyle = colour; g.most = Math.max(g.most, alpha(reader.fillStyle)); g.least = Math.min(g.least, alpha(reader.fillStyle)); g.first = g.first || reader.fillStyle; } };
  raw.createPattern = X.createPattern; X.createPattern = function (im) { var p = raw.createPattern.apply(this, arguments); if (p && (im instanceof HTMLImageElement || im instanceof HTMLVideoElement || im instanceof HTMLCanvasElement)) pictures.add(p); return p; };

  // the same calls again on a small canvas: a picture erases, and so does code that is not asked about (it lies on top); `ask` says whose paint stays
  function replay(ask) {
    var W = main.canvas.width, H = main.canvas.height, k = SW / W, cv = document.createElement('canvas'), depth = 0; cv.width = SW; cv.height = Math.max(1, Math.round(H * k));
    var c = cv.getContext('2d', { willReadFrequently: true });
    function at(m) { raw.setTransform.call(c, k * m.a, k * m.b, k * m.c, k * m.d, k * m.e, k * m.f); }
    function build(p) { raw.beginPath.call(c); for (var i = 0; i < p.n; i++) { var s = p.list[i]; at(s[1]); raw[s[0]].apply(c, s[2]); } }
    ops.forEach(function (o) {
      if (o.k === 'text') return;
      if (o.k === 'save') { c.save(); depth += 1; return; } if (o.k === 'restore') { if (depth) { c.restore(); depth -= 1; } return; }
      if (o.path && !(o.a[0] instanceof Path2D)) build(o.path); at(o.m); if (o.k === 'clip') { c.clip.apply(c, o.a); return; }
      c.globalAlpha = o.al; c.fillStyle = o.fs; c.strokeStyle = o.ss; c.lineWidth = o.lw; c.lineCap = o.lc; c.lineJoin = o.lj; if (o.dash) c.setLineDash(o.dash);
      c.globalCompositeOperation = o.k === 'erase' || !ask(o) ? 'destination-out' : 'source-over'; raw[o.n].apply(c, o.a); });
    var d = c.getImageData(0, 0, cv.width, cv.height).data, on = new Uint8Array(cv.width * cv.height), n = 0; for (var i = 0; i < on.length; i++) if (d[i * 4 + 3] >= SEEN) { on[i] = 1; n += 1; }
    return { on: on, n: n, w: cv.width, h: cv.height, share: n / on.length }; }
  raw.setTransform = X.setTransform;
  function areas(s) {          // the connected painted areas, the largest first
    var out = [], stack = [], on = s.on.slice(); for (var i = 0; i < on.length; i++) { if (!on[i]) continue; var a = { n: 0, x0: s.w, y0: s.h, x1: 0, y1: 0 }; stack.push(i); on[i] = 0;
      while (stack.length) { var q = stack.pop(), x = q % s.w, y = (q - x) / s.w; a.n += 1; a.x0 = Math.min(a.x0, x); a.x1 = Math.max(a.x1, x + 1); a.y0 = Math.min(a.y0, y); a.y1 = Math.max(a.y1, y + 1);
        for (var dy = -1; dy <= 1; dy++) for (var dx = -1; dx <= 1; dx++) { var nx = x + dx, ny = y + dy; if (nx < 0 || ny < 0 || nx >= s.w || ny >= s.h) continue; var j = ny * s.w + nx; if (on[j]) { on[j] = 0; stack.push(j); } } }
      out.push({ share: a.n / on.length, x0: a.x0 / s.w, x1: a.x1 / s.w, y0: a.y0 / s.h, y1: a.y1 / s.h }); }
    return out.sort(function (a, b) { return b.share - a.share; }); }
  function panels(W, H) {          // a shape with letters on it is a panel or a button; a strip with letters at the top edge is the score's bar
    ops.forEach(function (t, at) { if (t.k !== 'text') return;
      for (var i = at - 1; i >= 0; i--) { var o = ops[i]; if (o.k !== 'add' || t.x < o.x0 || t.x > o.x1 || t.y < o.y0 || t.y > o.y1) continue; var w = (o.x1 - o.x0) / W, h = (o.y1 - o.y0) / H;
        if (w * h > 0.25 || w > 0.6 && !(o.y0 <= H * 0.01 && h <= 0.16)) return;
        ops.forEach(function (p) { if (p.k === 'add' && p.x0 >= o.x0 - W * 0.01 && p.x1 <= o.x1 + W * 0.01 && p.y0 >= o.y0 - H * 0.02 && p.y1 <= o.y1 + H * 0.02) p.panel = true; }); return; } }); }
  function firstPicture(W) {          // where in the drawing the first picture of a character (not of a background) comes; -1 while there is none
    for (var i = 0; i < ops.length; i++) if (ops[i].k === 'erase' && ops[i].n === 'drawImage' && ops[i].x1 > ops[i].x0 && ops[i].x1 - ops[i].x0 <= 0.5 * W) return i; return -1; }
  function letters(W, H) {          // the shapes with letters on them that are too large for panels(): a dialog, a question, or a floor with a word on it
    var out = []; ops.forEach(function (t, at) { if (t.k !== 'text') return; for (var i = at - 1; i >= 0; i--) { var o = ops[i]; if (o.k !== 'add' && o.k !== 'erase' || t.x < o.x0 || t.x > o.x1 || t.y < o.y0 || t.y > o.y1) continue; if (o.k === 'add' && (o.x1 - o.x0) * (o.y1 - o.y0) < 0.9 * W * H) out.push(o); if (firstPicture(W) >= 0) return; } });          // no character at all: a quiz, whose letters stand on a card on a panel
    return out; }
  function board(W, H) {          // three rows and three columns, or more, of equal large pieces: a board, a well, a wall of gems
    var by = {}, out = []; ops.forEach(function (o) { if (o.k !== 'add' || o.panel) return; var w = o.x1 - o.x0, h = o.y1 - o.y0; if (w < CELL * W || h < CELL * H || w > 0.34 * W) return; var key = Math.round(w / 3) + 'x' + Math.round(h / 3), b = by[key] = by[key] || { xs: {}, ys: {}, ops: [] }; b.xs[Math.round(o.x0 / 3)] = 1; b.ys[Math.round(o.y0 / 3)] = 1; b.ops.push(o); });
    Object.keys(by).forEach(function (k) { if (Object.keys(by[k].xs).length >= 3 && Object.keys(by[k].ys).length >= 3) out = out.concat(by[k].ops); }); return out; }
  function sureWorld(W, H, used, people) {
    var first = firstPicture(W), over = first < 0 ? [] : ops.slice(first), not = used.concat(over, letters(W, H), board(W, H)), a = areas(replay(function (o) { return !o.panel && !o.clear && !o.dark && not.indexOf(o) < 0; }))[0];
    if (first < 0 && !people.some(function (g) { return g.sure; }) && !ops.some(function (o) { return o.k === 'add' && !o.panel && not.indexOf(o) < 0 && o.x1 - o.x0 >= 0.9 * W; })) return false;          // nobody is on the screen and no one shape crosses it: two halves to touch
    return !!a && a.share >= SURE_SHARE && a.x0 <= SURE_EDGE && a.x1 >= 1 - SURE_EDGE && (a.y0 <= SURE_EDGE || a.y1 >= 1 - SURE_EDGE) && a.share >= SURE_FULL * (a.x1 - a.x0) * (a.y1 - a.y0); }
  function isBar(W, H, a) {          // a strip that is a bar and no floor: letters on it, or one shape that makes most of it was painted over the characters
    function common(o) { return Math.max(0, Math.min(o.x1, a.x1 * W) - Math.max(o.x0, a.x0 * W)) * Math.max(0, Math.min(o.y1, a.y1 * H) - Math.max(o.y0, a.y0 * H)); }
    var first = firstPicture(W); return letters(W, H).some(function (o) { return common(o) > 0; }) || first >= 0 && ops.slice(first).some(function (o) { return o.k === 'add' && !o.panel && 2 * common(o) >= (a.x1 - a.x0) * W * (a.y1 - a.y0) * H; }); }
  function sureFigure(g, W) {
    if (g.ops.some(function (o) { return PERSON[o.lib]; })) return true; if (firstPicture(W) >= 0) return false;          // a sword, a hoop or a flag beside the hero
    return upright(g); }
  function upright(g) {
    var w = g.x1 - g.x0, h = g.y1 - g.y0, round = g.ops.filter(function (o) { return o.path && o.path.n && o.path.list.slice(0, o.path.n).every(function (s) { return s[0] === 'arc' || s[0] === 'ellipse' || s[0] === 'moveTo' || s[0] === 'closePath'; }); }).length;
    var inside = g.ops.some(function (o) { return o.x1 - o.x0 >= 0.94 * w && o.y1 - o.y0 >= 0.94 * h; });          // a gauge, a door, a card: one shape holds the others
    return g.full && h >= SURE_TALL * w && round < ROUND * g.ops.length && !inside; }
  function figures(W, H) {          // one call of the library's character, or small solid shapes that touch and were drawn one after the other (NEAR: the ground under the feet was drawn long before them)
    var small = ops.filter(function (o) { return o.k === 'add' && !o.panel && !SCENERY[o.lib] && !THING[o.lib] && o.x1 > o.x0 && o.y1 > o.y0 && (o.x1 - o.x0) * (o.y1 - o.y0) <= PIECE * W * H && o.x1 - o.x0 <= 0.3 * W && o.y1 - o.y0 <= 0.6 * H; }).slice(-600), of = small.map(function (_, i) { return i; });
    function root(i) { while (of[i] !== i) i = of[i] = of[of[i]]; return i; }
    var gap = W * 0.004; small.forEach(function (a, i) { for (var j = Math.max(0, i - (PERSON[a.lib] ? 200 : NEAR)); j < i; j++) { var b = small[j]; if (PERSON[a.lib] || PERSON[b.lib]) { if (a.call === b.call && a.lib === b.lib) of[root(i)] = root(j); } else if (a.x0 < b.x1 + gap && b.x0 < a.x1 + gap && a.y0 < b.y1 + gap && b.y0 < a.y1 + gap) of[root(i)] = root(j); } });
    var groups = {}; small.forEach(function (o, i) { var r = root(i), g = groups[r] = groups[r] || { ops: [], colours: {}, x0: 1e9, y0: 1e9, x1: 0, y1: 0 }; g.ops.push(o); g.colours[o.colour] = 1; g.x0 = Math.min(g.x0, o.x0); g.x1 = Math.max(g.x1, o.x1); g.y0 = Math.min(g.y0, o.y0); g.y1 = Math.max(g.y1, o.y1); });
    var all = Object.keys(groups).map(function (r) { return groups[r]; }).filter(function (g) {
      var w = g.x1 - g.x0, h = g.y1 - g.y0, person = g.ops.some(function (o) { return PERSON[o.lib]; });
      if (h > FIGURE_HIGH * H || w > FIGURE_WIDE * W || h < FIGURE_LOW * H * (person ? 0.5 : 1)) return false;
      g.full = person || g.ops.length >= FIGURE_CALLS && Object.keys(g.colours).length >= FIGURE_COLOURS && w <= FIGURE_FLAT * h;
      if (!g.full && (g.ops.length < 3 || h < 1.3 * w || g.ops.filter(function (o) { return Math.abs(o.x1 - o.x0 - g.ops[0].x1 + g.ops[0].x0) < 1 && Math.abs(o.y1 - o.y0 - g.ops[0].y1 + g.ops[0].y0) < 1; }).length >= 0.7 * g.ops.length)) return false;          // a figure of strokes or of two colours is kept, never sure; a column of equal tiles is none
      // a hat, a sword or an aura on a character that is a picture is no character
      return !ops.some(function (o) { return o.k === 'erase' && o.n === 'drawImage' && o.x1 - o.x0 <= 0.5 * W && Math.max(0, Math.min(o.x1, g.x1) - Math.max(o.x0, g.x0)) * Math.max(0, Math.min(o.y1, g.y1) - Math.max(o.y0, g.y0)) >= 0.5 * w * h; }); })
      .sort(function (a, b) { return b.ops.length - a.ops.length; });
    var few = all.slice(0, 4).filter(function (g) { var s = replay(function (o) { return g.ops.indexOf(o) >= 0; }); g.share = s.share; return s.share >= 0.0015; });
    few.total = all.length; return few; }          // four are looked at; how many there are is what a repair is judged by
  function company(W, H, people) {          // the hero's picture (the tallest of a character's size; a strip of the background at the edge of the screen is taller) and the upright figures of shapes that are there with him: where each stands on the screen and in the world
    var hero = null; ops.forEach(function (o) { var h = o.y1 - o.y0; if (o.k === 'erase' && o.n === 'drawImage' && o.x1 - o.x0 <= 0.5 * W && h >= FIGURE_LOW * H && h <= FIGURE_HIGH * H && (!hero || h > hero.h)) hero = { x: (o.x0 + o.x1) / 2, y: o.y1, h: h }; });
    var men = people.filter(function (g) { return !g.sure && g.full && upright(g) && !!hero && g.y1 - g.y0 >= BESIDE_LOW * hero.h && g.y1 - g.y0 <= BESIDE_HIGH * hero.h; });
    return men.map(function (g) { var x = (g.x0 + g.x1) / 2, y = g.y1; return { x: x, y: y, wx: x - base.e, wy: y - base.f, rx: x - hero.x, ry: y - hero.y, h: (g.y1 - g.y0) / H, hero: hero.h, W: W, shapes: g.ops.length }; }); }
  function beside() {
    var last = null, rows = []; looks.forEach(function (l) { if (!l.men.length) return; var m = l.men.slice().sort(function (a, b) { return last ? Math.hypot(a.x - last.x, a.y - last.y) - Math.hypot(b.x - last.x, b.y - last.y) : 0; })[0]; rows.push(m); last = m; });
    if (!half(rows.length)) return null;
    function way(k) { var v = rows.map(function (r) { return r[k]; }); return Math.max.apply(null, v) - Math.min.apply(null, v); }
    var W = rows[0].W, far = { screen: Math.max(way('x'), way('y')) / W, world: Math.max(way('wx'), way('wy')) / W, hero: Math.max(way('rx'), way('ry')) / rows[0].hero };
    return { looks: rows.length, shapes: middle(rows, 'shapes'), tall: middle(rows, 'h'), moved: { screen: Math.round(far.screen * 1000) / 1000, world: Math.round(far.world * 1000) / 1000, hero: Math.round(far.hero * 1000) / 1000 },
             moves: far.screen >= MOVES && far.world >= MOVES && far.hero >= 1 }; }
  function lone(W, H, used) {          // one shape of a character's size: a path of LONE_STEPS steps or more, a Path2D, or a drawing made off the screen. A round spot, a card and a bar are none
    var found = null, tries = 0; ops.slice().reverse().forEach(function (o) {
      var own = o.k === 'add' && o.n === 'drawImage', p2 = o.n === 'fill' && o.a[0] instanceof Path2D; if (!own && !p2 && o.path && o.path.list.slice(0, o.path.n).filter(function (s) { return s[0] === 'arcTo'; }).length >= 4) return;          // a card of the kit's rrect
      if (tries >= 12 || o.k !== 'add' || o.panel || o.lib || used.indexOf(o) >= 0 || !own && !p2 && (o.n !== 'fill' || o.path.n < LONE_STEPS)) return;
      function size(w, h) { return h >= FIGURE_LOW * H && h <= FIGURE_HIGH * H && w <= FIGURE_WIDE * W && w <= FIGURE_FLAT * h; }
      if (!p2 && !size(o.x1 - o.x0, o.y1 - o.y0)) return; tries += 1;
      var a = areas(replay(function (q) { return q === o; }))[0]; if (!a || a.share < 0.0015 || !size((a.x1 - a.x0) * W, (a.y1 - a.y0) * H)) return;
      if (ops.some(function (q) { return q.k === 'erase' && q.n === 'drawImage' && q.x1 - q.x0 <= 0.5 * W && Math.max(0, Math.min(q.x1, a.x1 * W) - Math.max(q.x0, a.x0 * W)) * Math.max(0, Math.min(q.y1, a.y1 * H) - Math.max(q.y0, a.y0 * H)) >= 0.5 * (a.x1 - a.x0) * W * (a.y1 - a.y0) * H; })) return;
      if (!found || a.y1 - a.y0 > found.tall) found = { tall: a.y1 - a.y0, off: own }; });
    return found; }
  function look() {
    var W = main.canvas.width, H = main.canvas.height, out = { scenery: [] }; panels(W, H);
    var people = figures(W, H), used = []; people.forEach(function (g) { g.sure = sureFigure(g, W); if (g.full) used = used.concat(g.ops); }); people.sort(function (a, b) { return b.sure - a.sure; });
    if (people.length) out.figure = { n: people.total, shapes: people[0].ops.length, tall: (people[0].y1 - people[0].y0) / H, sure: people[0].sure, library: people.some(function (g) { return g.ops.some(function (o) { return PERSON[o.lib]; }); }) };
    out.men = company(W, H, people);
    var one = lone(W, H, used); if (one) out.single = one;
    var rest = replay(function (o) { return !o.panel && used.indexOf(o) < 0; }), all = areas(rest); out.painted = rest.share;
    var big = all.filter(function (a) { return a.share >= WORLD_SHARE && (a.x1 - a.x0 >= SPAN || a.y1 - a.y0 >= SPAN); })[0]; if (big) { out.world = big; big.sure = sureWorld(W, H, used, people); big.bar = isBar(W, H, big); } out.pieces = rest.share - (big ? big.share : 0);
    Object.keys(SCENERY).forEach(function (n) { if (ops.some(function (o) { return o.lib === n; }) && replay(function (o) { return o.lib === n; }).share >= 0.005) out.scenery.push(n); });
    looks.push(out); }
  function sure(rows) { return half(rows.filter(function (r) { return r.sure; }).length); }
  function half(n) { return looks.length > 0 && n >= looks.length * HALF; }
  function middle(rows, key) { var v = rows.map(function (r) { return r[key]; }).sort(function (a, b) { return a - b; }); return Math.round(v[Math.floor(v.length / 2)] * 1000) / 1000; }
  function result() {
    var worlds = looks.filter(function (l) { return l.world; }).map(function (l) { return l.world; }), people = looks.filter(function (l) { return l.figure; }).map(function (l) { return l.figure; }), alone = looks.filter(function (l) { return l.single; }).map(function (l) { return l.single; });
    var scenery = Object.keys(SCENERY).filter(function (n) { return half(looks.filter(function (l) { return l.scenery.indexOf(n) >= 0; }).length); });
    return { looks: looks.length, world: half(worlds.length) ? { share: middle(worlds, 'share'), x0: middle(worlds, 'x0'), x1: middle(worlds, 'x1'), y0: middle(worlds, 'y0'), y1: middle(worlds, 'y1'), sure: sure(worlds), bar: half(worlds.filter(function (w) { return w.bar; }).length), looks: worlds.length } : null, scenery: scenery,
             character: half(people.length) ? { count: middle(people, 'n'), shapes: middle(people, 'shapes'), tall: middle(people, 'tall'), sure: sure(people), library: people.some(function (p) { return p.library; }), looks: people.length } : null,
             beside: beside(),
             single: half(alone.length) ? { tall: middle(alone, 'tall'), off_screen: alone.some(function (a) { return a.off; }), looks: alone.length } : null,
             pieces: looks.length ? middle(looks, 'pieces') : 0 }; }

  var studio, armed = false;
  function hook(def) {
    if (!def || typeof def.draw !== 'function') return; var draw = def.draw;
    def.draw = function (g, c) { if (!armed || on || g.status !== 'playing') return draw.apply(this, arguments);
      main = c; base = c.getTransform(); ops = []; path = fresh(); on = true; var done = false; try { var r = draw.apply(this, arguments); done = true; return r; } finally { on = false; if (done) look(); ops = []; } }; }
  Object.defineProperty(window, 'Studio', { configurable: true, get: function () { return studio; }, set: function (v) { studio = v; if (!v || !v.game || v.__seen) return; v.__seen = true;
    var game = v.game, art = v.art; v.game = function (def) { hook(def); return game.apply(this, arguments); };
    var seen = {}; Object.keys(art).forEach(function (n) { var f = art[n]; seen[n] = typeof f !== 'function' || !(SCENERY[n] || PERSON[n] || THING[n]) ? f : function () { var was = lib; if (!was) { lib = n; call += 1; } try { return f.apply(this, arguments); } finally { lib = was; } }; }); v.art = seen; } });
  window.__drawn = { arm: function (yes) { armed = !!yes; looks = []; }, result: result };
})();"""

_READY = "() => { const s = window.__studio && window.__studio.stats().art; return !!s && (!s.hero.declared || s.hero.loaded) && s.stages.loaded === s.stages.declared && s.sprites.loaded === s.sprites.declared; }"


def measure_dir(directory: str, *, launch=None) -> dict:
    """The page in `directory`, played once by the probe's own bot on a computer's screen. {'status': 'measured', ...} or {'status': 'NOT_RUN', 'reason'}: never an exception."""
    server = None
    try:
        server, url = serve_dir(directory)
        with _chromium()() as p:
            browser = (launch or _launch)(p)
            try:
                page = browser.new_page(viewport=DESKTOP)
                page.set_default_timeout(OP_MS)
                page.add_init_script(SCRIPT)
                page.goto(url, wait_until='load')
                page.wait_for_function(_READY, timeout=20_000)
                world = page.evaluate('() => { window.__studio.freeze(true); return window.__studio.world(); }')
                out = {'looks': 0}
                for every in (EVERY, 6):               # a play that ends in seconds is looked at more often
                    page.evaluate('() => { window.__studio.start(); window.__drawn.arm(true); }')
                    out = page.evaluate('([n, s, e]) => { window.__studio.run(n, s, e); return window.__drawn.result(); }', [60 * SECONDS, _bot(world['W'], world['H']), every])
                    if out['looks'] >= MIN_LOOKS:
                        roles = page.evaluate('() => window.__studio.stats().art.sprites.roles')
                        if out['beside']:
                            out['beside']['seconds'] = round(out['beside']['looks'] * every / 60, 1)
                        return {'status': 'measured', **out, 'never_drawn': sorted(r for r, u in roles.items() if u['kind'] in PEOPLE and u['loaded'] and not u['draws'] and not u['animated'])}
                return {'status': 'NOT_RUN', 'reason': f"only {out['looks']} moments of play were seen"}
            finally:
                browser.close()
    except Exception as exc:        # noqa: BLE001 -- information about a game that passed: what could not be measured is said
        return {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {str(exc)[:300]}'}
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


def sandbox_script() -> str:
    """The probe's source and this file's in one script (the sandbox has no omni_prod): the code the tests run."""
    from . import probe as P
    future, own = 'from __future__ import annotations\n', 'from .probe import DESKTOP, _bot, _chromium, _launch, serve_dir\n'
    texts = [Path(P.__file__).read_text(encoding='utf-8'), Path(__file__).read_text(encoding='utf-8')]
    if future not in texts[0] or future not in texts[1] or own not in texts[1]:
        raise RuntimeError('drawn: the imports of the source changed; sandbox_script must follow')
    return texts[0].replace(future, '', 1) + '\n\n' + texts[1].replace(future, '', 1).replace(own, '', 1) + "\n\nif __name__ == '__main__':\n    print(RESULT + json.dumps(measure_dir('.')), flush=True)\n"


def parse(stdout: str) -> dict | None:
    for line in reversed((stdout or '').splitlines()):
        if line.startswith(RESULT):
            try:
                out = json.loads(line[len(RESULT):])
            except ValueError:
                return None
            return out if isinstance(out, dict) else None
    return None
