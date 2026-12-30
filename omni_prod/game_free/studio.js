/* 148AI Studio: the kit a free-form game is written against (2026-12-12, owner: "no templates, a game written freely").
 *
 * The model writes the game itself (rules, look, feel) as JavaScript and calls this kit for everything that is hard to get right
 * and must be right on every game: a screen-filling canvas on a phone held either way, a fixed 60 Hz step, input from a keyboard,
 * a mouse, a finger and on-screen controls, particles, screen shake, hit-stop, tweens, a camera, synthesized sound and music with
 * real envelopes, start / pause / end screens in Hebrew, Arabic or English, a HUD that is readable on any background, and a seeded
 * random source so a play can be replayed exactly (the probe plays every game twice and compares).
 *
 * Studio.game({...}) is the only entry point. Nothing here touches the network, the page outside the canvas, or storage but one
 * best-score key and one save entry per game (g.save / g.load: JSON, 64 KB at most, the kit is the only writer). Effects use their own random stream (g.fx), never the simulation's (g.rand), so juice cannot change a play.
 */
(function () {
  'use strict';
  var STEP = 1 / 60;
  var SAVE_KIT = window.StudioSave;           // taken before any game code runs, then removed from the page: a game cannot wrap it to reach the storage the kit hands it
  try { delete window.StudioSave; } catch (e) { window.StudioSave = undefined; }
  var ROSTER_KIT = window.StudioRoster;       // the choosing screen of a fighting game (roster.js): only a page with a roster carries it
  try { delete window.StudioRoster; } catch (e) { window.StudioRoster = undefined; }
  var KEYS = { ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right', ArrowUp: 'up', KeyW: 'up', ArrowDown: 'down', KeyS: 'down',
               Space: 'action', Enter: 'action', KeyZ: 'action', KeyJ: 'action', KeyX: 'action2', ShiftLeft: 'action2', KeyK: 'action2', KeyC: 'action3', KeyL: 'action3', KeyV: 'action4', Semicolon: 'action4' };
  var ACTION_NAMES = ['action', 'action2', 'action3', 'action4'];
  var DEF_KEYS = ['title', 'lang', 'texts', 'init', 'update', 'draw', 'drawUI', 'controls', 'hud', 'seed', 'theme', 'lives', 'timeLimit', 'sound', 'onEnd', 'music', 'relayout', 'mirror'];
  var WORDS = {
    he: { start: 'התחילו', again: 'שוב', resume: 'המשך', paused: 'הפסקה', score: 'נקודות', best: 'שיא', lives: 'חיים', time: 'זמן', mute: 'השתקה', pause: 'הפסקה', newbest: 'שיא חדש!', notsaved: 'ההתקדמות לא נשמרת במכשיר הזה' },
    ar: { start: 'ابدأ', again: 'مرة أخرى', resume: 'متابعة', paused: 'إيقاف مؤقت', score: 'نقاط', best: 'الأفضل', lives: 'أرواح', time: 'الوقت', mute: 'كتم', pause: 'إيقاف', newbest: 'رقم قياسي!', notsaved: 'التقدم غير محفوظ على هذا الجهاز' },
    en: { start: 'Start', again: 'Play again', resume: 'Resume', paused: 'Paused', score: 'Score', best: 'Best', lives: 'Lives', time: 'Time', mute: 'Mute', pause: 'Pause', newbest: 'New best!', notsaved: 'Progress is not saved on this device' } };
  var EASE = {
    linear: function (t) { return t; }, in: function (t) { return t * t; }, out: function (t) { return 1 - (1 - t) * (1 - t); },
    inOut: function (t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; },
    outBack: function (t) { var c = 1.70158; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); },
    outElastic: function (t) { return t === 0 || t === 1 ? t : Math.pow(2, -10 * t) * Math.sin((t * 10 - 0.75) * (2 * Math.PI / 3)) + 1; },
    outBounce: function (t) { var n = 7.5625, d = 2.75; if (t < 1 / d) return n * t * t; if (t < 2 / d) return n * (t -= 1.5 / d) * t + 0.75;
      if (t < 2.5 / d) return n * (t -= 2.25 / d) * t + 0.9375; return n * (t -= 2.625 / d) * t + 0.984375; } };

  // The kit's own icons (sound on, sound off, pause) are drawn line art in the colour of the text, never emoji: an emoji glyph is a different picture on every phone, in its own colours,
  // and looks pasted onto the game (the owner's game, 2026-12-20: a loudspeaker and a pause sign drawn by the phone's emoji font).
  var SVG = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">';
  var ICONS = { sound: SVG + '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="currentColor"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6"/><path d="M18.2 6.4a8 8 0 0 1 0 11.2"/></svg>',
                muted: SVG + '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="currentColor"/><path d="M16 9.5l5 5M21 9.5l-5 5"/></svg>',
                pause: SVG + '<rect x="6.5" y="5" width="3.6" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.9" y="5" width="3.6" height="14" rx="1.2" fill="currentColor" stroke="none"/></svg>' };
  // A keyboard line belongs in texts.keys (shown only where there is no touch); the prompt says so and the model does it. On a device with touch the kit removes, as a narrow
  // backup, only what is plainly keyboard and never game text: (a) a bracketed alternative that names a key, "(או החצים)", "(or the arrows)", "(أو الأسهم)"; (b) a sentence that
  // begins with a keyboard marker: the word keyboard (with "on", "with", "using", "via" and "a", "the", "your" before it) followed at once by ":", ",", "?" or a dash:
  // "Keyboard: ...", "On your keyboard, ...", "מקלדת: ...", "עם המקלדת: ...", "لوحة المفاتيح: ...", "باستخدام لوحة المفاتيح: ...". A marker that asks ("Using a keyboard? Arrows
  // steer.") goes with the sentence that answers it when that sentence names a key or is itself a keyboard line; otherwise both stay; at the end of the text it goes. Nothing else: "the golden key", "dodge the arrows", "(5 magic keys)", "With the keyboard warrior gone" and "on the
  // keyboard of the old piano" stay, and so may a hint written another way ("הקש רווח כדי לקפוץ"), the accepted cost. If nothing is left, the text is shown as written.
  var NL = '[^\\w\\u05d0-\\u05ea\\u0600-\\u06ff]';
  var KEY = new RegExp('(?:^|' + NL + ')(?:space\\s*bar|spacebar|space|enter|arrow\\s*keys?|arrows?|wasd|keys?|shift|esc|[ובלהמשכ]{0,3}(?:חצים|חיצים|חץ|מקשים|מקשי|מקש|רווח|אנטר)|(?:[وفبل]?(?:ال)?)(?:أسهم|مسافة|مفتاح|مفاتيح))(?=$|' + NL + ')', 'i');
  var ALTERNATIVE = new RegExp('^[\\s(\\[]*(?:or|או|أو)' + NL);
  var KEYBOARD_WORD = '(?:'
    + '(?:(?:on|with|using|via)\\s+(?:(?:a|the|your)\\s+)?)?keyboard'
    + '|(?:ו?(?:עם|בעזרת|דרך)\\s+)?ו?[בלמ]?ה?מקלדת'
    + '|(?:[وف]?(?:باستخدام|عبر|على|من|ب)\\s*)?لوحة\\s+المفاتيح'
    + ')';
  // the marker, then its punctuation: ':', ',', '?' or a dash with a space after it ("Keyboard - arrows", "Keyboard — arrows"); "Keyboard-Cat", "במקלדתו של המלך",
  // "במקלדת הקסומה" and "the keyboard warrior" are a story
  var KEYBOARD_START = new RegExp('^\\s*' + KEYBOARD_WORD + '\\s*(?:[:,?\u060c\u061f]|[\\-\u2013\u2014\u05be](?=\\s))', 'i');
  var KEYBOARD_ASKS = new RegExp('^\\s*' + KEYBOARD_WORD + '\\s*[?\u061f]\\s*$', 'i');      // the marker alone, as a question: "Using a keyboard?"
  function withoutKeyHints(text) {
    var src = String(text || '').trim();                                     // a space or newline after a last bare question must not count as its answer
    var out = src.replace(/\s*[(\[][^()\[\]]*[)\]]/g, function (m) { return ALTERNATIVE.test(m) && KEY.test(m) ? '' : m; });
    var parts = out.match(/[^.!?\u061f\u06d4]+[.!?\u061f\u06d4]*/g) || [];
    var kept = [], answer = false;
    parts.forEach(function (sn) {
      if (answer) { var q = answer; answer = false; if (KEY.test(sn)) return; if (!KEYBOARD_START.test(sn)) kept.push(q); }      // a bare question and its answer go together when the answer names a key ("Using a keyboard? Arrows steer.") or is a keyboard line itself; otherwise both stay
      if (KEYBOARD_START.test(sn)) { answer = KEYBOARD_ASKS.test(sn) ? sn : false; return; }
      kept.push(sn); });
    out = kept.join('').replace(/\s+([.,!?\u061f])/g, '$1').trim();
    return out || src.trim(); }

  function fail(msg) { throw new Error('Studio: ' + msg); }
  function rng(seed) { var s = (seed >>> 0) || 1;
    return function () { s |= 0; s = s + 0x6D2B79F5 | 0; var t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function lerp(a, b, t) { return a + (b - a) * t; }

  // ---------------------------------------------------------------- sound
  function makeAudio(g) {
    var ctx = null, master = null, broken = false, played = 0, muted = false, musicOn = null;
    function ensure() {
      if (broken || ctx) return ctx;
      try { var AC = window.AudioContext || window.webkitAudioContext; ctx = new AC(); master = ctx.createGain(); master.gain.value = muted ? 0 : 0.9;
        var comp = ctx.createDynamicsCompressor(); master.connect(comp); comp.connect(ctx.destination); }
      catch (e) { broken = true; ctx = null; }
      return ctx;
    }
    function noiseBuf() { var c = ctx, b = c.createBuffer(1, c.sampleRate * 0.5, c.sampleRate), d = b.getChannelData(0);
      var r = rng(7); for (var i = 0; i < d.length; i++) d[i] = r() * 2 - 1; return b; }
    // spec: {type, freq, to, dur, vol, attack, release, noise, cutoff, delay}. Frequencies glide freq -> to over dur.
    function voice(spec, at) {
      if (!ensure() || broken || g.def.sound === false) return;
      try {
        var t0 = (at || ctx.currentTime) + (spec.delay || 0), dur = spec.dur || 0.15, att = spec.attack || 0.004, rel = spec.release || Math.min(0.12, dur * 0.6);
        var vol = (spec.vol === undefined ? 0.25 : spec.vol), out = ctx.createGain();
        out.gain.setValueAtTime(0.0001, t0); out.gain.exponentialRampToValueAtTime(Math.max(0.0002, vol), t0 + att);
        out.gain.setValueAtTime(Math.max(0.0002, vol), t0 + Math.max(att, dur - rel)); out.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
        var tail = out;
        if (spec.cutoff) { var f = ctx.createBiquadFilter(); f.type = spec.filter || 'lowpass'; f.frequency.setValueAtTime(spec.cutoff, t0);
          if (spec.cutoffTo) f.frequency.exponentialRampToValueAtTime(spec.cutoffTo, t0 + dur); f.connect(out); tail = f; }
        if (spec.noise) { var n = ctx.createBufferSource(); n.buffer = noiseBuf(); n.loop = true; n.connect(tail); n.start(t0); n.stop(t0 + dur + 0.05); }
        if (spec.freq) { var o = ctx.createOscillator(); o.type = spec.type || 'sine'; o.frequency.setValueAtTime(spec.freq, t0);
          if (spec.to) o.frequency.exponentialRampToValueAtTime(Math.max(20, spec.to), t0 + dur); o.connect(tail); o.start(t0); o.stop(t0 + dur + 0.05); }
        out.connect(master); played += 1;
      } catch (e) { broken = true; }
    }
    var PRESET = {
      coin: [{ type: 'triangle', freq: 880, to: 1320, dur: 0.12, vol: 0.2 }, { type: 'sine', freq: 1760, dur: 0.18, vol: 0.12, delay: 0.06 }],
      jump: [{ type: 'square', freq: 260, to: 620, dur: 0.16, vol: 0.09, cutoff: 2400 }],
      land: [{ type: 'sine', freq: 120, to: 50, dur: 0.1, vol: 0.3 }, { noise: 1, dur: 0.06, vol: 0.08, cutoff: 900 }],
      hit: [{ noise: 1, dur: 0.18, vol: 0.28, cutoff: 1800, cutoffTo: 200 }, { type: 'sawtooth', freq: 200, to: 60, dur: 0.18, vol: 0.18 }],
      hurt: [{ type: 'sawtooth', freq: 420, to: 90, dur: 0.32, vol: 0.2, cutoff: 1500 }, { noise: 1, dur: 0.12, vol: 0.12, cutoff: 1200 }],
      shoot: [{ type: 'square', freq: 900, to: 180, dur: 0.13, vol: 0.08, cutoff: 3000 }],
      explode: [{ noise: 1, dur: 0.5, vol: 0.4, cutoff: 2200, cutoffTo: 80 }, { type: 'sine', freq: 90, to: 30, dur: 0.45, vol: 0.4 }],
      powerup: [{ type: 'triangle', freq: 392, dur: 0.1, vol: 0.2 }, { type: 'triangle', freq: 523, dur: 0.1, vol: 0.2, delay: 0.08 }, { type: 'triangle', freq: 784, dur: 0.22, vol: 0.2, delay: 0.16 }],
      win: [{ type: 'triangle', freq: 523, dur: 0.16, vol: 0.22 }, { type: 'triangle', freq: 659, dur: 0.16, vol: 0.22, delay: 0.14 },
            { type: 'triangle', freq: 784, dur: 0.16, vol: 0.22, delay: 0.28 }, { type: 'triangle', freq: 1047, dur: 0.5, vol: 0.24, delay: 0.42 }],
      lose: [{ type: 'sawtooth', freq: 330, to: 110, dur: 0.7, vol: 0.16, cutoff: 1200, cutoffTo: 200 }],
      click: [{ type: 'sine', freq: 640, to: 480, dur: 0.05, vol: 0.14 }],
      whistle: [{ type: 'sine', freq: 2900, to: 2750, dur: 0.45, vol: 0.12, attack: 0.02 }, { noise: 1, dur: 0.45, vol: 0.04, cutoff: 3500, filter: 'bandpass' }],
      kick: [{ type: 'sine', freq: 150, to: 45, dur: 0.14, vol: 0.5 }, { noise: 1, dur: 0.05, vol: 0.14, cutoff: 800 }],
      splash: [{ noise: 1, dur: 0.4, vol: 0.22, cutoff: 3000, cutoffTo: 400 }],
      swoosh: [{ noise: 1, dur: 0.22, vol: 0.12, cutoff: 600, cutoffTo: 4000, filter: 'bandpass' }],
      crowd: [{ noise: 1, dur: 1.2, vol: 0.1, cutoff: 900, attack: 0.3, release: 0.6, filter: 'bandpass' }] };
    var SCALES = { minor: [0, 2, 3, 5, 7, 8, 10], major: [0, 2, 4, 5, 7, 9, 11], pent: [0, 3, 5, 7, 10], lydian: [0, 2, 4, 6, 7, 9, 11] };
    function hz(m) { return 440 * Math.pow(2, (m - 69) / 12); }
    var api = {
      play: function (name) { var p = PRESET[name]; if (!p) fail('no sound named ' + name + '; names: ' + Object.keys(PRESET).join(', ')); p.forEach(function (s) { voice(s); }); },
      tone: function (spec) { voice(spec); },
      names: function () { return Object.keys(PRESET); },
      // A seeded generative loop: a bass line, a soft arpeggio and a pulse, in a scale. {bpm, root (MIDI note), scale, energy 0..1}
      music: function (o) {
        o = o || {}; api.stopMusic();
        if (!ensure() || broken || g.def.sound === false || g.def.music === false) return;
        var bpm = clamp(o.bpm || 104, 60, 180), root = o.root || 48, sc = SCALES[o.scale || 'minor'] || fail('music scale: ' + Object.keys(SCALES).join(', '));
        var energy = clamp(o.energy === undefined ? 0.6 : o.energy, 0, 1), r = rng(g.seed + 99), beat = 60 / bpm, bar = 0, nextAt = ctx.currentTime + 0.1, step = 0;
        var deg = [0, 0, 3, 4, 0, 5, 3, 4];
        musicOn = setInterval(function () {
          if (!ctx || g.status === 'paused') return;
          while (nextAt < ctx.currentTime + 0.4) {
            var s = step % 8, chord = deg[Math.floor(step / 8) % deg.length], bassN = root + sc[chord % sc.length] - 12;
            if (s % 4 === 0) voice({ type: 'triangle', freq: hz(bassN), dur: beat * 1.8, vol: 0.12, attack: 0.01, cutoff: 700 }, nextAt);
            if (energy > 0.3 && s % 2 === 1) voice({ type: 'sine', freq: hz(root + sc[(chord + (r() * 4 | 0) * 2) % sc.length] + 12), dur: beat * 0.7, vol: 0.05 * energy + 0.02, cutoff: 2200 }, nextAt);
            if (energy > 0.5 && s % 2 === 0) voice({ noise: 1, dur: 0.04, vol: 0.025 * energy, cutoff: 7000, filter: 'highpass' }, nextAt);
            nextAt += beat / 2; step += 1;
          }
        }, 60);
      },
      stopMusic: function () { if (musicOn) { clearInterval(musicOn); musicOn = null; } },
      setMuted: function (m) { muted = !!m; if (master) master.gain.value = muted ? 0 : 0.9; },
      muted: function () { return muted; },
      unlock: function () { if (ensure() && ctx.state === 'suspended') ctx.resume(); },
      info: function () { return { played: played, broken: broken, music: !!musicOn, muted: muted }; } };
    return api;
  }

  // ---------------------------------------------------------------- the game object
  function game(def) {
    if (!def || typeof def !== 'object') fail('Studio.game needs an object');
    Object.keys(def).forEach(function (k) { if (DEF_KEYS.indexOf(k) < 0) fail('unknown key ' + k + '; allowed: ' + DEF_KEYS.join(', ')); });
    ['title', 'lang', 'texts', 'init', 'update', 'draw'].forEach(function (k) { if (def[k] === undefined) fail('missing ' + k); });
    var L = WORDS[def.lang] || fail('lang must be he, ar or en');
    var T = def.texts; ['start', 'win', 'lose'].forEach(function (k) { if (typeof T[k] !== 'string' || !T[k].trim()) fail('texts.' + k + ' must be text'); });
    if (T.keys !== undefined && typeof T.keys !== 'string') fail('texts.keys must be text (the keyboard line, shown only where there is no touch)');
    var rtl = def.lang !== 'en', theme = Object.assign({ bg: '#0b1020', text: '#ffffff', accent: '#ffd166' }, def.theme || {});
    // "n / m" under right-to-left text: the spaced slash is neutral, so the bidi algorithm shows the two numbers in the REVERSE order ("2 / 3" reads as "3 / 2": an owner's wave
    // counter looked like 5/1). Every counter the page or the canvas shows is wrapped in a left-to-right isolate (U+2066 .. U+2069), whoever wrote the string.
    var LRI = '\u2066', PDI = '\u2069', COUNTER_RE = /(?<![\d\/\u2066]|\d\.)(\d{1,3})(\s*\/\s*)(\d{1,3})(?![\d\/]|\.\d)/g, counterTexts = {}, counterOverflow = false,
        WORD_COUNTER_RE = /\d\s*(?:of|out of|\u05de\u05ea\u05d5\u05da|\u05e2\u05d3)\s*\d/i,
        STEP_RE = /stage|level|wave|round|lap|chapter|step|part|\blv\b|\u05e9\u05dc\u05d1|\u05e8\u05de\u05d4|\u05d2\u05dc|\u05e1\u05d9\u05d1\u05d5\u05d1|\u05de\u05d7\u05d6\u05d5\u05e8|\u05e4\u05e8\u05e7|\u05de\u05e9\u05d9\u05de\u05d4|\u05e7\u05e8\u05d1/i;
    function isolate(str) { return typeof str === 'string' ? str.replace(COUNTER_RE, LRI + '$1$2$3' + PDI) : str; }
    var ctl = Object.assign({ move: null, buttons: [], pointer: null }, def.controls || {});
    // PHONE PLAY (OMNI_GAME_PHONE_PLAY, the owner 2026-12-23): the page of such a build says so (assemble.py PHONE_BLOCK). Without it nothing below that asks PHONE changes anything.
    //  * every game with movement has ONE movement control on a phone, a stick at the left: 'lr' is a stick that slides sideways only (it never offers a direction that does nothing);
    //  * a movement game on a phone has a nearer world (420 units tall). A phone held upright shows it turned a quarter (fit, turnBody): no turn is asked of the player.
    var PHONE = window.__phone === true, moves = !!ctl.move, stickAxis = ctl.move === 'lr' ? 'x' : 'xy', PHONE_BASE = 420, PHONE_MAX_SIDE = 500;
    if (PHONE && moves) ctl.move = 'stick';
    // The directions the stick SHOWS: a control that does nothing is not offered. 'lr' has two. controls.ways names fewer than four for a stick in all directions. A fighting game with a roster has no drawn
    // crouch, and no jump unless its fighters have that motion, so its stick shows no "down" and no "up"; the stick still reports them, because down together with a button is the special strike.
    var WAYS = ['left', 'right', 'up', 'down'], ways = stickAxis === 'x' ? ['left', 'right'] : WAYS.slice();
    if (PHONE && moves && stickAxis === 'xy') {
      if (ctl.ways !== undefined) { if (!Array.isArray(ctl.ways) || !ctl.ways.length || ctl.ways.some(function (w) { return WAYS.indexOf(w) < 0; })) fail("controls.ways is a list of some of 'left', 'right', 'up', 'down'");
        ways = WAYS.filter(function (w) { return ctl.ways.indexOf(w) >= 0; }); }
      if (((window.__art || {}).roster || []).length) ways = ways.filter(function (w) { return w !== 'down'; }).filter(function (w) { return w !== 'up' || ((window.__art.motions || {})[window.__art.roster[0]] || {}).jump; }); }
    var canvas = document.getElementById('game'), c2 = canvas.getContext('2d'), ui = document.getElementById('ui');
    // How much of the world the game draws with code while generated art is on (the probe warns, never refuses; the canvas is wrapped only when the page carries generated art, so a game without it is unchanged): a fillRect covering at least WORLD_RECT_SHARE of the canvas, counted only inside the game's own draw().
    var codeDrawing = false, WORLD_RECT_SHARE = 0.08, worldCode = { bigRects: 0, largest: 0 }, rawFillRect = c2.fillRect;
    // What counts is what is still SEEN of those fills when draw() ends (2026-12-25): the screen is a grid of MASK_W x MASK_H points, each knows whether a picture or a fill lies on top. A picture drawn over a fill takes its points,
    // and only one that was really drawn and has no see-through part; a see-through fill (a night tint, a vignette, the glow of a lamp) leaves a point what it was. The parts still seen of all of them are added up.
    // Not seen here: a floor drawn as a path (c.fill), and a picture cut by c.clip().
    var MASK_W = 32, MASK_H = 18, TINT = 0.7, mask = null, fills = [], solid = typeof WeakMap === 'function' ? new WeakMap() : null, thin = solid && new WeakMap();
    function maskPoints(x, y, w, h, by) {          // by: a fill's number, -1 a picture, 0 a see-through fill of the last number (only where nothing lies yet). Only the points under the drawing are looked at; the answer is how many
      var m = c2.getTransform(), det = m.a * m.d - m.b * m.c, sx = MASK_W / canvas.width, sy = MASK_H / canvas.height, n = 0; if (!det || !isFinite(det + x + y + w + h)) return 0;
      var xa = m.a * x + m.c * y + m.e, ya = m.b * x + m.d * y + m.f, xw = m.a * w, yw = m.b * w, xh = m.c * h, yh = m.d * h;
      var left = Math.max(0, Math.ceil((xa + Math.min(0, xw) + Math.min(0, xh)) * sx - 0.5)), right = Math.min(MASK_W - 1, Math.floor((xa + Math.max(0, xw) + Math.max(0, xh)) * sx - 0.5));
      var top = Math.max(0, Math.ceil((ya + Math.min(0, yw) + Math.min(0, yh)) * sy - 0.5)), low = Math.min(MASK_H - 1, Math.floor((ya + Math.max(0, yw) + Math.max(0, yh)) * sy - 0.5)), slant = m.b || m.c;
      for (var r = top; r <= low; r++) for (var q = left; q <= right; q++) {
        if (slant) { var px = (q + 0.5) / sx - m.e, py = (r + 0.5) / sy - m.f, u = (px * m.d - py * m.c) / det, v = (py * m.a - px * m.b) / det; if (u < Math.min(x, x + w) || u > Math.max(x, x + w) || v < Math.min(y, y + h) || v > Math.max(y, y + h)) continue; }
        n += 1; var at = r * MASK_W + q; if (by) mask[at] = by; else if (!mask[at]) mask[at] = fills.length; }
      return n; }
    function alpha(style) { var a = /^rgba\(.*,\s*([\d.]+)\)$/.exec(style); return a ? +a[1] : 1; }          // the context gives every colour back as #rrggbb or rgba(r, g, b, a)
    function tint() { var st = c2.fillStyle; return c2.globalCompositeOperation !== 'source-over' || (typeof st === 'string' ? c2.globalAlpha * alpha(st) < TINT : c2.globalAlpha < TINT || !!thin && thin.get(st) === true); }
    function wholePicture(im) {          // no see-through part: looked at once, 16 x 16 points of it
      if (!solid || typeof HTMLImageElement !== 'function' || !(im instanceof HTMLImageElement) || !im.complete || !im.naturalWidth) return false;
      if (!solid.has(im)) { var ok = true, cv = document.createElement('canvas'), x; cv.width = cv.height = 16; try { x = cv.getContext('2d'); x.drawImage(im, 0, 0, 16, 16); var d = x.getImageData(0, 0, 16, 16).data; for (var i = 3; i < d.length; i += 4) if (d[i] < 250) ok = false; } catch (e) { ok = false; } solid.set(im, ok); }
      return solid.get(im); }
    function maskStart() { if (window.__art && stageImgs.every(function (im) { return im.complete; })) {          // not while a picture is on its way; one that failed is complete too, and what the game fills then is seen
      mask = []; fills = []; } }
    function maskEnd() { if (!mask) return; var left = fills.map(function () { return 0; }), all = 0, most = 0, parts = 0; if (fills.length) mask.forEach(function (n) { if (n > 0) left[n - 1] += 1; }); mask = null;
      fills.forEach(function (f, i) { var share = f.n ? f.share * left[i] / f.n : 0; if (share) parts += 1; all += share; most = Math.max(most, share); });
      if (all < WORLD_RECT_SHARE) return; worldCode.bigRects += parts; if (most > worldCode.largest) worldCode.largest = most; }
    function maskPicture(a) {          // called after the picture was drawn
      if (!mask || c2.globalAlpha < 0.95 || c2.globalCompositeOperation !== 'source-over' || !wholePicture(a[0])) return; var n = a.length, r = n >= 9 ? [a[5], a[6], a[7], a[8]] : n >= 5 ? [a[1], a[2], a[3], a[4]] : [a[1], a[2], a[0].width, a[0].height]; maskPoints(r[0], r[1], r[2], r[3], -1); }
    // a gradient is a tint when no stop of it covers, or when it is a round one that fades out (a glow, a vignette)
    if (window.__art && thin) {
      ['createLinearGradient', 'createRadialGradient', 'createConicGradient'].forEach(function (n) { var make = c2[n]; if (!make) return; c2[n] = function () { var gr = make.apply(c2, arguments), add = gr.addColorStop, full = 0, clear = 0;
        gr.addColorStop = function (at, colour) { add.call(gr, at, colour); var was = c2.fillStyle; c2.fillStyle = colour; if (alpha(c2.fillStyle) < TINT) clear += 1; else full += 1; c2.fillStyle = was; thin.set(gr, !full || clear > 0 && n === 'createRadialGradient'); }; return gr; }; }); }
    if (window.__art) c2.fillRect = function (x, y, w, h) {
      if (codeDrawing) { var m = c2.getTransform(), share = Math.abs(w * m.a) * Math.abs(h * m.d) / Math.max(1, canvas.width * canvas.height); if (!mask) share = 0;
        if (share >= WORLD_RECT_SHARE) { var f = { n: 0, share: 0 }; fills.push(f); f.n = maskPoints(x, y, w, h, tint() ? 0 : fills.length);
          var x0 = m.a * x + m.e, x1 = x0 + m.a * w, y0 = m.d * y + m.f, y1 = y0 + m.d * h, on = function (p, q, most) { return Math.max(0, Math.min(most, Math.max(p, q)) - Math.max(0, Math.min(p, q))) / most; };
          f.share = m.b || m.c ? f.n / (MASK_W * MASK_H) : on(x0, x1, canvas.width) * on(y0, y1, canvas.height); } }          // its part on the screen, exact: a floor of 8.5% may lie between two rows of the grid
      return rawFillRect.apply(c2, arguments); };
    var g = { def: def, lang: def.lang, rtl: rtl, theme: theme, seed: def.seed || 1, status: 'title', score: 0, lives: def.lives === undefined ? 0 : def.lives, time: 0,
              W: 960, H: 540, scale: 1, steps: 0, frames: 0, state: {}, cam: { x: 0, y: 0, zoom: 1 }, best: 0, isTouch: false };
    g.rand = rng(g.seed); g.fx = rng(g.seed ^ 0x9e3779b9);
    g.randInt = function (a, b) { return a + Math.floor(g.rand() * (b - a + 1)); };
    g.pick = function (arr) { return arr[Math.floor(g.rand() * arr.length)]; };
    g.clamp = clamp; g.lerp = lerp; g.ease = EASE;
    g.sound = makeAudio(g);
    // the customer's own pictures (a photo of a child, a pet, a logo), carried as files next to the page: g.photo(i) is an Image once loaded, else null
    g.photos = (window.__photos || []).map(function (src) { var im = new Image(); im.src = src; return im; });
    g.photo = function (i) { var im = g.photos[i]; return im && im.complete && im.naturalWidth ? im : null; };
    // generated art (omni_prod/game_studio_art.py): a cartoon hero on a flat green that is keyed out here, and illustrated stage backgrounds
    var ART = window.__art || {}, stageImgs = (ART.stages || []).map(function (src) { var im = new Image(); im.src = src; return im; });
    var heroImg = ART.hero ? (function () { var im = new Image(); im.src = ART.hero; return im; })() : null, heroKeyed = null;
    function ready(im) { return !!im && im.complete && im.naturalWidth > 0; }
    function keyOut(img) {       // chroma key: green out, a soft edge, the green spill taken off the edge, and the tight box of what is left
      var s = Math.min(1, 720 / img.naturalHeight), w = Math.max(1, Math.round(img.naturalWidth * s)), h = Math.max(1, Math.round(img.naturalHeight * s));
      var cv = document.createElement('canvas'); cv.width = w; cv.height = h; var x = cv.getContext('2d'); x.drawImage(img, 0, 0, w, h);
      var d = x.getImageData(0, 0, w, h), p = d.data, x0 = w, y0 = h, x1 = 0, y1 = 0;
      for (var i = 0; i < p.length; i += 4) {
        var r = p[i], gr = p[i + 1], b = p[i + 2], dom = gr - Math.max(r, b), a = 255;
        if (gr > 90 && dom > 36) a = Math.round(255 * clamp(1 - (dom - 36) / 70, 0, 1));
        if (a > 0 && a < 255 || dom > 14) p[i + 1] = Math.min(gr, Math.max(r, b) + 8);      // despill
        p[i + 3] = a;
        if (a > 40) { var px = (i / 4) % w, py = Math.floor(i / 4 / w); if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py; }
      }
      x.putImageData(d, 0, 0); cv.bbox = x1 > x0 ? { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 } : { x: 0, y: 0, w: w, h: h };
      return cv; }
    g.hero = function () { if (heroKeyed) return heroKeyed; if (!ready(heroImg)) return null; try { heroKeyed = keyOut(heroImg); } catch (e) { heroKeyed = null; } return heroKeyed; };
    g.stage = function (i) { var im = stageImgs[i]; return ready(im) ? im : null; };
    g.stageCount = stageImgs.length;
    // Live backgrounds (game_motion.make_live_background): ART.live[i] is a muted looping MP4 of stage i whose first frame is the stage picture. The game still gets the PICTURE from g.stage(i)
    // (the same Image, the same size, the same ground line: g.groundY reads it); c2.drawImage swaps in the playing video when it draws that picture. A video that cannot play (a phone in battery
    // saver refuses autoplay until a touch, an error, a codec, another shape than the picture, a tab in the background) leaves the picture: nothing is lost, the stage is the drawn one.
    var liveVids = {}, liveFailed = {}, liveWanted = -1;
    function liveStart(i) {          // made when a stage is first DRAWN, never before: a page loads the video of the stage the player is in, not the five of the game (a phone's data and memory)
      var src = (ART.live || [])[i]; if (!src || liveFailed[i] || typeof document === 'undefined' || !document.createElement) return null;
      var v = document.createElement('video'); v.muted = true; v.loop = true; v.playsInline = true; v.preload = 'auto'; v.setAttribute('playsinline', ''); v.setAttribute('muted', '');
      v.setAttribute('webkit-playsinline', ''); v.setAttribute('aria-hidden', 'true'); v.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0.01;pointer-events:none';
      v.addEventListener('error', function () { liveFailed[i] = true; delete liveVids[i]; if (v.parentNode) v.parentNode.removeChild(v); });
      function go() { if (document.hidden || liveWanted !== i) return; var p = v.play && v.play(); if (p && p.catch) p.catch(function () {}); }
      v.addEventListener('canplay', go); v.__go = go;
      ['pointerdown', 'touchstart', 'keydown', 'click'].forEach(function (n) { document.addEventListener(n, go, { passive: true }); });
      v.src = src; liveVids[i] = v; if (document.body) document.body.appendChild(v); return v; }
    document.addEventListener('visibilitychange', function () { Object.keys(liveVids).forEach(function (i) { var v = liveVids[i]; if (document.hidden) v.pause(); else if (v.__go) v.__go(); }); });
    function liveFor(im) {
      if (frozen) return null;      // the probe froze the game to replay it: the still picture is drawn, so two replays give one canvas (a playing video would give two different hashes: nondeterministic, input_ignored)
      var i = stageImgs.indexOf(im); if (i < 0 || !(ART.live || [])[i]) return null;
      if (ROSTER && liveWanted !== i) Object.keys(liveVids).forEach(function (k) { if (+k === i) return; var x = liveVids[k]; x.pause(); x.removeAttribute('src'); x.load(); if (x.parentNode) x.parentNode.removeChild(x); delete liveVids[k]; });      // a fighting game holds the video of ONE arena
      if (liveWanted !== i) { Object.keys(liveVids).forEach(function (k) { if (+k !== i) liveVids[k].pause(); }); liveWanted = i; }       // one video plays at a time: the stage on the screen
      var v = liveVids[i] || liveStart(i); if (!v) return null;
      if (v.paused && !document.hidden && v.__go) v.__go();
      if (v.readyState < 2 || v.paused || v.ended || !v.videoWidth || !ready(im)) return null;
      return Math.abs(v.videoWidth / v.videoHeight - im.naturalWidth / im.naturalHeight) <= 0.02 ? v : null; }
    // The ground of a stage picture: the art manifest declares, per stage, walk_top and walk_bottom (0..1 of the picture's height from the top; declared by the request to the painter, never measured: window.__art.walk[i]).
    // g.groundY(i, frac, fallback) is the world y of the line at frac (0 = the far edge of that band, 1 = the near edge) for the picture of stage i, laid out the way Studio.art.backdrop lays it out on THIS screen
    // (cover fit, anchored to the BOTTOM; it ignores the camera, so keep g.cam.y at 0 and g.cam.zoom at 1 on a stage picture; call it every update or draw, never store it), so after a turn or at another size the feet stay on the drawn floor. Without the declaration, while the picture loads, or for a frac that is not a number it returns fallback (the game's own line), else null.
    // The declared band of stage i and the height its picture is drawn at, or null: no band, a band that is not one, or a picture that has not loaded.
    function laid(i) {
      var w = (ART.walk || [])[i], im = stageImgs[i];
      if (!w || typeof w.walk_top !== 'number' || typeof w.walk_bottom !== 'number' || !(w.walk_top >= 0 && w.walk_bottom <= 1 && w.walk_top < w.walk_bottom) || !ready(im)) return null;
      return { w: w, im: im, h: im.naturalHeight * Math.max(g.H / im.naturalHeight, g.W / im.naturalWidth) }; }
    g.groundY = function (i, frac, fallback) {
      var a = laid(i), f = frac === undefined ? 1 : frac, fb = typeof fallback === 'number' ? fallback : null;
      if (!a || typeof f !== 'number' || !isFinite(f)) return fb;
      var w = a.w, im = a.im, h = a.h;
      return g.H - h - g.stageLift(im) + h * (w.walk_top + clamp(f, 0, 1) * (w.walk_bottom - w.walk_top)); };
    // THE FLOOR MEETS THE BUTTONS: on a touch screen the buttons can begin above the far edge of a generated floor (a d-pad is three rows high) and the hero stood behind them. The picture is then drawn that much
    // higher (Studio.art.backdrop, which fills the bottom with its own mirror, under the buttons) and g.groundY moves with it. 0 without a declared band, without a finger, and for a game that draws the stage itself.
    // Only once Studio.art.backdrop was given the real g: a stage painted any other way (a pattern, a copy on another canvas, backdrop with an object of its own) is never raised, and a line that moved would float.
    var ownStage = false, raised = false;
    g.stageRaise = function (im) { raised = true; return g.stageLift(im); };
    g.stageLift = function (im) {
      var a = laid(stageImgs.indexOf(im));
      return ownStage || !raised || !a || !isTouchScreen() ? 0 : Math.max(0, g.safe.bottom - a.h * (1 - a.w.walk_top)); };
    // every other generated picture (game_studio_art.draw_sprites): a transparent sprite per role the game named. g.drawSprite draws the picture, or calls the
    // game's own code-drawn fallback ONLY when that role has no picture (it fell back, or it has not loaded); both are counted per role for the probe.
    var spriteImgs = {}, spriteUse = {};
    Object.keys(ART.sprites || {}).forEach(function (r) { var im = new Image(); im.__role = r; im.src = ART.sprites[r]; spriteImgs[r] = im; });
    function use(r) { return spriteUse[r] || (spriteUse[r] = { draws: 0, fallback: 0, loading: 0, animated: 0 }); }
    function pending(im) { return !!im && !im.complete; }      // declared and still loading: the fallback drawn meanwhile is counted apart
    function poseMark(role) { return typeof role === 'string' && role.indexOf('@') > 0 ? role.split('@') : null; }      // g.poseRole's answer for a role that has sheets: base@state@the-role-it-would-have-been
    g.sprite = function (role) { var pm = poseMark(role), im = spriteImgs[pm ? pm[2] : role]; return ready(im) ? im : null; };
    // The animation sheets (game_studio_art.draw_sheets): per role, the frames of its walk (and its action) that Google drew, four pictures each. g.drawSprite plays them BY ITSELF, with
    // no call from the game: the same role drawn at a place that changes between frames is walking (the frames change at SHEET_FPS), drawn at the same place it stands (the idle picture).
    // The direction is the sign of its last x change unless the game passes o.face. No frame is ever drawn by the code; a role with no sheet draws exactly as before.
    var SHEET_FPS = 8, ACTION_FPS = 16, ACTION_GAP = 12, sheetImgs = {}, walkTrack = {}, callIdx = {}, passive = false;
    Object.keys(ART.sheets || {}).forEach(function (r) { sheetImgs[r] = {}; Object.keys(ART.sheets[r]).forEach(function (a) {
      sheetImgs[r][a] = ART.sheets[r][a].map(function (src) { var im = new Image(); im.__sheetRole = r; im.src = src; return im; }); }); });
    function sheetReady(r, a) { var f = sheetImgs[r] && sheetImgs[r][a]; return !!f && f.length > 0 && f.every(ready) ? f : null; }
    function walkFrame(role, x, y, o, mode) {
      // The frame and the direction are a function of the GAME's state only (its step count and where the role was drawn at each step), never of the screen's refresh. One track per draw of a role
      // in a render pass (the key is the role and the order of the draw, callIdx, cleared at the start of every render()); a track is written at most once per step and never by the
      // animation loop's own render while the probe has the game frozen (passive); begin() clears every track, so a replay from the same seed and input gives the same picture whatever the
      // browser did in between. mode: undefined = the role walks if it moved in the last 0.2 s (a direct g.drawSprite); 'still' = the game says idle or jump: no frame, at once;
      // 'walk' = the game says walk (g.poseRole): the walk frames; 'action' = the action frames, from the first one at each new action (a gap of more than one step restarts them).
      var k = role + '#' + (callIdx[role] = (callIdx[role] || 0) + 1), tr = walkTrack[k];
      if (!tr) { if (passive) tr = { x: x, y: y, moved: -9, face: 1, step: g.steps }; else tr = walkTrack[k] = { x: x, y: y, moved: -9, face: 1, step: g.steps }; }
      else if (!passive && tr.step !== g.steps) {
        var dx = x - tr.x, dy = y - tr.y;
        if (Math.abs(dx) + Math.abs(dy) > 0.25) { tr.moved = g.time; if (Math.abs(dx) > 0.25) tr.face = dx < 0 ? -1 : 1; }
        tr.x = x; tr.y = y; tr.step = g.steps;
      }
      var face = (o && o.face === -1) ? -1 : (o && o.face === 1) ? 1 : tr.face, frames, at;
      if (mode === 'action') {
        // an action starts from its first frame when it was not drawn as an action in the last ACTION_GAP steps (a hero drawn every second step, or every third by the probe's sample(), is
        // still in the same action) and whenever the track was drawn in another state in between (a new action after one step of standing starts again)
        if (!passive && tr.aStep !== g.steps) { if (tr.aStep === undefined || g.steps - tr.aStep > ACTION_GAP) tr.aAt = g.time; tr.aStep = g.steps; }
        frames = sheetReady(role, 'action'); at = tr.aAt === undefined ? g.time : tr.aAt;
        return { frames: frames, action: 'action', stand: !frames, index: frames ? Math.floor((g.time - at) * ACTION_FPS) % frames.length : 0, face: face };      // 16 a second: the strike (frame 2 of 4) shows by the 4th step
      }
      if (!passive) tr.aStep = undefined;
      var walking = mode === 'still' ? false : mode === 'walk' ? true : g.time - tr.moved < 0.2;
      frames = walking ? sheetReady(role, 'walk') : null;
      return { frames: frames, action: 'walk', stand: !frames, index: frames ? Math.floor(g.time * SHEET_FPS) % frames.length : 0, face: face }; }
    // The body, not the picture, keeps its size from one state to the next. Google draws the standing hero, the walk sheet and the action sheet each in its own box (an empty margin round the
    // standing one; a sheet is cut to the union of its four frames, so a raised hand makes its box taller and the body in it smaller), and g.drawSprite's height h means the height of the box.
    // With a role's sheets loaded, the pictures are therefore measured once (alpha above 40: the box of the figure and its area) and drawn so that the area of the figure on the screen is the
    // same in every state (the area of a figure barely moves with an arm or a foot; its box does), the standing picture cut to its figure so that its feet are on y and the frames cut to the
    // union of their figures. No picture is changed on disk, nothing is asked of Google, and a picture that cannot be measured (a tainted canvas) is drawn as before.
    function measure(im) {
      if (im.__m !== undefined) return im.__m;
      var m = null;
      try {
        var w = im.naturalWidth, hh = im.naturalHeight, cv = document.createElement('canvas'); cv.width = w; cv.height = hh;
        var cx = cv.getContext('2d'); cx.drawImage(im, 0, 0); var d = cx.getImageData(0, 0, w, hh).data, x0 = w, y0 = hh, x1 = -1, y1 = -1, n = 0, sx = 0, X, Y;
        for (Y = 0; Y < hh; Y++) for (X = 0; X < w; X++) if (d[(Y * w + X) * 4 + 3] > 40) { n++; sx += X; if (X < x0) x0 = X; if (X > x1) x1 = X; if (Y < y0) y0 = Y; if (Y > y1) y1 = Y; }
        if (n) m = { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1, area: n, cx: sx / n + 0.5 };
      } catch (e) { m = null; }
      im.__m = m; return m; }
    function bodyOf(role, action) {      // { im: the frames' union box set on each of them, k: the draw height of this state over the standing one's } or null
      var frames = sheetReady(role, action), idle = spriteImgs[role];
      if (!frames || !ready(idle)) return null;
      var key = '__b_' + action, cached = idle[key]; if (cached !== undefined) return cached;
      var mi = measure(idle), ms = frames.map(measure), out = null;
      if (mi && ms.every(function (m) { return !!m; })) {
        var x0 = Math.min.apply(null, ms.map(function (m) { return m.x; })), y0 = Math.min.apply(null, ms.map(function (m) { return m.y; })),
            x1 = Math.max.apply(null, ms.map(function (m) { return m.x + m.w; })), y1 = Math.max.apply(null, ms.map(function (m) { return m.y + m.h; })),
            area = ms.reduce(function (a, m) { return a + m.area; }, 0) / ms.length;
        var cs = ms.map(function (m) { return m.cx; }).sort(function (a, b) { return a - b; }), c = (cs[(cs.length - 1) >> 1] + cs[cs.length >> 1]) / 2,      // the body's middle: the median of the frames' centres of area
            hw = Math.max.apply(null, ms.map(function (m) { return Math.max(c - m.x, m.x + m.w - c); }));
        frames.forEach(function (f) { f.bbox = { x: c - hw, y: y0, w: 2 * hw, h: y1 - y0 }; });      // widened both ways round the centre: a kick or a sword on one side does not slide the body
        out = { k: ((y1 - y0) / mi.h) * Math.sqrt(mi.area / area), idle: sym(mi) };
      }
      idle[key] = out; return out; }
    function sym(m) { var hw = Math.max(m.cx - m.x, m.x + m.w - m.cx); return { x: m.cx - hw, y: m.y, w: 2 * hw, h: m.h }; }      // a picture's figure box, widened both ways round its centre of area
    function poseBody(base, role) {      // a pose picture of a role with sheets (-walk-a, -walk-b, -jump, -action): the same body size and the same middle as the standing picture, or null
      var im = spriteImgs[role], idle = spriteImgs[base];
      if (!ready(im) || !ready(idle) || !(bodyOf(base, 'walk') || bodyOf(base, 'action'))) return null;
      if (im.__pb !== undefined) return im.__pb;
      var m = measure(im), mi = measure(idle), out = null;
      if (m && mi) out = { k: (m.h / mi.h) * Math.sqrt(mi.area / m.area), box: sym(m) };
      im.__pb = out; return out; }
    function warmBodies() {      // measure the pictures once they are in, not in the middle of the first jump or strike (one picture is about 100 ms)
      Object.keys(sheetImgs).forEach(function (r) {
        if (!ready(spriteImgs[r]) || !sheetReady(r, 'walk') || !sheetReady(r, 'action') || spriteImgs[r].__warm) return;
        bodyOf(r, 'walk'); bodyOf(r, 'action'); ['-walk-a', '-walk-b', '-jump', '-action'].forEach(function (s) { if (ready(spriteImgs[r + s])) poseBody(r, r + s); });
        spriteImgs[r].__warm = true; }); }
    function drawIdle(c, role, im, x, y, h, o) {      // the standing picture, cut to its figure when the role's sheets are in (so its feet are on y), as before otherwise
      var b = bodyOf(role, 'walk') || bodyOf(role, 'action');
      if (!b) return drawStill(c, role, im, x, y, h, o);
      im.bbox = b.idle;
      try { return window.StudioArt.sprite(c, im, x, y, h, o); } finally { delete im.bbox; } }
    // Phone play: a still picture has an empty margin round its figure, and it was drawn by its frame: a character floated above the ground by the margin under its feet, and a hero stood on the empty
    // space above a platform. A character keeps its size and its lowest pixel is on y (the empty rows under it are cut, so its shadow, a squash and a turn are at its feet too). An obstacle or a prop
    // is drawn by its figure, so its top is where the game thinks it is, unless that would make it wider than its picture was (a flat log): that one keeps its size and stands on y. What does not
    // stand (a shot, a coin) and a role of no known kind are drawn as before. (The videos are already cut so.)
    function figureBox(im) {      // the box of the figure as shares of the picture, measured once on a small copy (a few milliseconds); null when it cannot be measured
      if (im.__fb !== undefined) return im.__fb;
      var out = null, k = Math.min(1, 256 / Math.max(im.naturalWidth, im.naturalHeight)), w = Math.max(1, Math.round(im.naturalWidth * k)), hh = Math.max(1, Math.round(im.naturalHeight * k));
      try { var cv = document.createElement('canvas'); cv.width = w; cv.height = hh; var cx = cv.getContext('2d'); cx.drawImage(im, 0, 0, w, hh);
        var d = cx.getImageData(0, 0, w, hh).data, x0 = w, y0 = hh, x1 = -1, y1 = -1;
        for (var Y = 0; Y < hh; Y++) for (var X = 0; X < w; X++) if (d[(Y * w + X) * 4 + 3] > 40) { if (X < x0) x0 = X; if (X > x1) x1 = X; if (Y < y0) y0 = Y; if (Y > y1) y1 = Y; }
        if (x1 >= 0) out = { x: x0 / w, y: y0 / hh, w: (x1 - x0 + 1) / w, h: (y1 - y0 + 1) / hh };
      } catch (e) { out = null; }
      im.__fb = out; return out; }
    function drawStill(c, role, im, x, y, h, o) {
      var b = PHONE && !(o && o.center) && !im.bbox ? figureBox(im) : null, kind = (ART.kinds || {})[role];
      if (!b) return window.StudioArt.sprite(c, im, x, y, h, o);
      var thing = kind === 'obstacle' || kind === 'prop', whole = thing && b.w <= b.h * 1.02, low = b.y + b.h;
      if (!thing && role !== 'hero' && ['hero', 'enemy', 'boss', 'npc', 'pose'].indexOf(kind) < 0) return window.StudioArt.sprite(c, im, x, y, h, o);
      im.bbox = whole ? { x: b.x * im.naturalWidth, y: b.y * im.naturalHeight, w: b.w * im.naturalWidth, h: b.h * im.naturalHeight } : { x: 0, y: 0, w: im.naturalWidth, h: low * im.naturalHeight };
      try { return window.StudioArt.sprite(c, im, x, y, whole ? h : h * low, o); } finally { delete im.bbox; } }
    // `mirror` of the definition: the roles whose pictures face the wrong way. They are drawn flipped, standing pictures and videos alike; a game that exists is corrected by an edit and nothing is bought.
    var MIRROR = {};
    if (def.mirror !== undefined) { if (!Array.isArray(def.mirror) || def.mirror.some(function (r) { return typeof r !== 'string' || !r; })) fail('mirror is a list of sprite roles, for example mirror: [\'enemy\']'); def.mirror.forEach(function (r) { MIRROR[r] = true; }); }
    function mirrored(role) { var pm = poseMark(role), base = String(pm ? pm[0] : role).replace(/-(walk-a|walk-b|jump|action)$/, ''); return MIRROR[base] === true || MIRROR[role] === true; }
    g.sheetFrames = function (role, action) { var f = sheetReady(role, action); return f ? f.length : 0; };
    g.drawSprite = function (c, role, x, y, h, o, fallback) {
      var pm = poseMark(role);
      if (motionImgs[pm ? pm[0] : role]) { var mr = drawMotion(c, pm ? pm[0] : role, pm ? pm[1] : null, x, y, h, o); if (mr) return mr; if (pm) role = pm[0]; }      // Google's video of that state, else the standing picture below
      if (!mirrored(role)) return drawPicture(c, role, x, y, h, o, fallback);
      c.save(); c.translate(x, 0); c.scale(-1, 1); c.translate(-x, 0); try { return drawPicture(c, role, x, y, h, o, fallback); } finally { c.restore(); } };
    function drawPicture(c, role, x, y, h, o, fallback) {
      var pm = poseMark(role), mode;
      if (pm) {          // g.poseRole of a role with sheets: the game said which state it is in
        if ((pm[1] === 'walk' || pm[1] === 'action') && sheetReady(pm[0], pm[1]) && g.sprite(pm[0])) { role = pm[0]; mode = pm[1]; }     // the sheet of that state, which has loaded
        else if ((pm[1] === 'idle' || pm[1] === 'jump') && pm[2] === pm[0]) { role = pm[0]; mode = 'still'; }                               // the standing picture at once: no walking frames
        else role = pm[2];                                                                                                                  // exactly the role poseRole gave before the sheets
      }
      var im = g.sprite(role);
      if (!im && role === 'hero' && !spriteImgs.hero && heroImg) {      // the cartoon of the customer's person is the role 'hero' of a pose series too: a pose with no picture stands as this figure
        if (g.hero()) return window.StudioArt.sprite(c, g.hero(), x, y, h, o);
        if (pending(heroImg)) { use(role).loading += 1; return false; } }
      if (im && sheetImgs[role]) { var w = walkFrame(role, x, y, o, mode); o = Object.assign({}, o || {}, { face: w.face }); if (w.frames) { use(role).animated += 1; var bd = bodyOf(role, w.action); return window.StudioArt.sprite(c, w.frames[w.index], x, y, bd ? h * bd.k : h, o); }
        if (w.stand) return drawIdle(c, role, im, x, y, h, o); }
      if (im && pm && role !== pm[0] && sheetImgs[pm[0]]) {      // a pose picture of a role with sheets: it also leaves the action track (a new action after a jump starts from its first frame), and has the standing body's size and middle
        walkFrame(pm[0], x, y, o, 'still'); var pb = poseBody(pm[0], role);
        if (pb) { im.bbox = pb.box; try { return window.StudioArt.sprite(c, im, x, y, h * pb.k, o); } finally { delete im.bbox; } } }
      if (im && PHONE) return drawStill(c, role, im, x, y, h, o);
      if (im) return window.StudioArt.sprite(c, im, x, y, h, o);
      if (pending(spriteImgs[role])) use(role).loading += 1; else use(role).fallback += 1;
      if (typeof fallback === 'function' && !window.__art) fallback(c); return false; }      // generated art is on: a role with no picture is not drawn by the code (the owner 2026-12-21); the probe reports it (art_role_missing)
    var heroPx = 0;      // the tallest the hero was drawn in this play, in screen pixels (with phone play on)
    if (PHONE) g.drawSprite = (function (draw) { return function (c, role, x, y, h, o, fallback) {
      var pm = poseMark(role), base = pm ? pm[0] : role;
      if (g.status === 'playing' && (base === 'hero' || (ART.kinds || {})[base] === 'hero')) { var m = c.getTransform(), px = h * Math.hypot(m.c, m.d) / view.dpr; if (isFinite(px) && px > heroPx) heroPx = px; }
      return draw(c, role, x, y, h, o, fallback); }; })(g.drawSprite);
    // the hero's pose series (game_studio_art kind 'pose'): the role to draw for a state. idle is the base role itself; walk alternates <base>-walk-a / -walk-b by t (8 steps a second);
    // jump and action are <base>-jump / <base>-action. A pose with no picture gives the base role (the standing hero), so the character never disappears; an unknown state raises.
    var POSE_STATES = { idle: 1, walk: 1, jump: 1, action: 1 };
    g.poseRole = function (base, state, t) {
      var pm = poseMark(base); if (pm) base = pm[0];      // the answer of an earlier g.poseRole is a base role too
      if (OWN && (base === 'hero' || (ART.kinds || {})[base] === 'hero' && !ROSTER)) askedNow('pose', String(state), null);
      if (motionImgs[base] && MOTION_STATES[state]) return base + '@' + state + '@' + base;      // a role with Google's videos: the state goes with the answer, g.drawSprite plays its motion
      if (VIDEO_ON && !POSE_STATES[state]) return base;      // with videos the model was told more states (and moves a validation or a repair may have dropped): what is not there is drawn standing, never an error
      if (!POSE_STATES[state]) throw new Error('g.poseRole: state must be idle, walk, jump or action, not ' + state);
      var role = state === 'idle' ? base : state === 'walk' ? base + (Math.floor((t || 0) * 8) % 2 ? '-walk-b' : '-walk-a') : base + '-' + state;
      role = ready(spriteImgs[role]) ? role : base;
      return sheetImgs[base] ? base + '@' + state + '@' + role : role; };      // a role with sheets: the state goes with the answer, g.drawSprite plays the sheet of that state or draws the role it would have been
    // Google's videos (game_motion.py), played as frames. ART.motions[role][motion] = {path, frames, fw, fh, fps, loop, src_h}: a strip of transparent frames cut from the video of that motion.
    // g.drawSprite plays the motion of the state the GAME says (g.poseRole(role, state, g.time)): a looping motion (idle, walk) from the game clock, any other from its first frame at each
    // new state and holds its last one until the state changes. A role with motions is drawn by these frames ONLY: no sx, sy, rot or bob (nothing is animated in code); a state with no video
    // shows the idle video, or the standing picture when there is none. Every motion is drawn at one scale: src_h is the height of its box in the video's own pixels, against the idle one's.
    var STRIDE = { walk: 0.9, run: 1.2 };          // games plan 2א: the ground one cycle of a walk or a run covers, in drawn heights (ESTIMATE: a person's two steps of walking are about 0.8 of their height; the run is the kit's own pace, not measured)
    var MOVING_HOLD_S = 0.35, VIDEO_ON = !!(ART.video_on || ART.motions || ART.live), motionImgs = {}, motionTrack = {}, MOTION_STATES = { idle: 1, walk: 1, jump: 1, 'strike-a': 1, 'strike-b': 1, hit: 1, win: 1, attack: 1, special: 1, fall: 1, action: 1, block: 1, run: 1, crouch: 1, 'get-up': 1, punch: 1, kick: 1 };
    (ART.moves || []).forEach(function (n) { MOTION_STATES[n] = 1; });      // a role's own moves (game_moves): the game names them as states
    // The motion a state plays for a role: "punch"/"kick" are the two strikes, a move is its "move-" motion, and what is missing takes the nearest thing that does not slide (run and walk for each other).
    function motionName(by, state) {
      var s = state === 'punch' ? 'strike-a' : state === 'kick' ? 'strike-b' : state;
      if (s === 'action') return by['strike-a'] ? 'strike-a' : 'attack';
      if (by[s]) return s;
      if (by['move-' + s]) return 'move-' + s;
      if (s === 'run' && by.walk) return 'walk';
      if (s === 'walk' && by.run) return 'run';
      if (s === 'attack' && by['strike-a']) return 'strike-a';
      return s; }
    // A strike, a blow taken, a get-up or a move is played to its end when the game goes back to standing or moving at once (a button read on one step only): a press is always seen.
    function motionRuns(by, name, since) { var e = by[name]; return !!e && (/^(strike-|move-)/.test(name) || name === 'attack' || name === 'special' || name === 'hit' || name === 'get-up') && since < e.d.frames / e.d.fps; }
    // A fighting game (ART.roster) has 8 fighters and more, seven strips each: they are NOT all loaded with the page. A strip is loaded when its fighter is about to be drawn (the choosing screen: the
    // standing motion of the fighter under the cursor; the "versus" screen: every motion of the two who fight), and a fighter who was not drawn for ROSTER_KEEP_FRAMES gives its strips back when more
    // than two are held. While the probe has the game frozen nothing is loaded or given back and only what was loaded at the freeze is drawn: two replays give one picture.
    var ROSTER = ART.roster && ART.roster.length ? {} : null, ROSTER_KEEP_FRAMES = 30, rosterNow = null;
    if (ROSTER) ART.roster.forEach(function (r) { ROSTER[r] = { drawn: -1 }; });
    function motionHere(e) { return ROSTER && frozen ? !!e.kept && ready(e.im) : ready(e.im); }
    function wantMotions(role, names) {
      var by = motionImgs[role]; if (!by || !ROSTER || !ROSTER[role] || frozen) return;
      ROSTER[role].drawn = g.frames;
      (names || Object.keys(by)).forEach(function (m) { var e = by[m]; if (!e || e.im) return; e.im = new Image(); e.im.__motionRole = role; e.im.src = e.d.path; if (e.d.clip) clipMake(e.d); if (e.im.decode) e.im.decode().catch(function () {}); }); }
    function rosterHeld() { return Object.keys(ROSTER || {}).filter(function (r) { var by = motionImgs[r] || {}; return Object.keys(by).some(function (m) { return !!by[m].im; }); }); }
    function rosterSweep() {
      if (!ROSTER || frozen) return; var held2 = rosterHeld(); if (held2.length <= 2) return;
      held2.sort(function (a, b) { return ROSTER[a].drawn - ROSTER[b].drawn; }).slice(0, held2.length - 2).forEach(function (r) { if (g.frames - ROSTER[r].drawn < ROSTER_KEEP_FRAMES) return;
        Object.keys(motionImgs[r]).forEach(function (m) { var e = motionImgs[r][m]; clipDrop(e.d); if (e.im) { e.im.removeAttribute('src'); e.im = null; } }); }); }
    function rosterFreeze() { if (ROSTER) Object.keys(motionImgs).forEach(function (r) { Object.keys(motionImgs[r]).forEach(function (m) { var e = motionImgs[r][m]; e.kept = ready(e.im); }); }); }
    function rosterReady(role) { var by = motionImgs[role] || {}; return Object.keys(by).every(function (m) { var im = by[m].im; return !!im && im.complete; }); }      // complete, also when a file is broken: a fight never waits for a file that will not come
    g.roster = function (list, o) {
      if (!ROSTER || !ROSTER_KIT) fail('g.roster: this game has no roster of fighters');
      rosterNow = ROSTER_KIT.make(g, { still: function () { punch = null; if (PHONE) { g.cam.x = g.cam.y = 0; g.cam.zoom = 1; camLead = 0; camDir = 0; camLast = null; } },      // its screens stand where the screen is, not where the last fight scrolled to
        all: ART.roster, gone: ART.roster_gone || [], fail: fail, want: wantMotions, ready: rosterReady, frozen: function () { return frozen; }, stages: stageImgs.length,
        picture: function (role) { return g.sprite(role) || (role === 'hero' ? g.hero() : null); },
        quiet: function (fn) { var was = codeDrawing; codeDrawing = false; kitText += 1; try { fn(); } finally { kitText -= 1; codeDrawing = was; } } }, list, o);
      return rosterNow; };
    Object.keys(ART.motions || {}).forEach(function (r) { motionImgs[r] = {}; Object.keys(ART.motions[r]).forEach(function (m) {
      var d = ART.motions[r][m]; if (ROSTER && ROSTER[r]) { motionImgs[r][m] = { im: null, d: d, kept: false }; return; }
      var im = new Image(); im.__motionRole = r; im.src = d.path; motionImgs[r][m] = { im: im, d: d }; }); });
    var clipsWaiting = !ROSTER && VIDEO_ON;       // the clips of a game without a roster are made once the page has its body (the first frame)
    function motionOf(role, state) {
      var by = motionImgs[role]; if (!by) return null;
      var want = motionName(by, state);
      if (ROSTER) return by[want] && motionHere(by[want]) ? { e: by[want], own: true } : by.idle && motionHere(by.idle) ? { e: by.idle, own: false } : null;
      if (by[want] && ready(by[want].im)) return { e: by[want], own: true };
      return by.idle && ready(by.idle.im) ? { e: by.idle, own: false } : null; }
    function motionRef(role) { var by = motionImgs[role], e = by && (by.idle || by.walk); if (e) return e.d.src_h; var k = Object.keys(by || {})[0]; return k ? by[k].d.src_h : 1; }
    // Each motion as its own short video (game_motion.cut_clip; ART.motions[role][motion].clip = {path, box, s}): the MP4 on Google's green, the green keyed out HERE, every frame, at the
    // video's own pace. One <video> per motion, loaded with the fighter's strips and left paused on its FIRST frame, so a press shows it at once; it is started by the state the game says and put
    // back on frame 0 when it stops being drawn. The strip is still carried and is what is drawn when the video cannot: not loaded yet, a phone that refuses or cannot decode it (said on the
    // screen), the probe's frozen game (two replays give one picture), a second character of the same role in another phase. box: where the clip lies over a strip frame, in frames.
    var clips = {}, clipsFailed = 0, clipsSaid = false, glKey = null, CLIP_STALL_S = 0.75, CLIP_SEEKS = 6, CLIP_PLAYS = 30, CLIP_STILL = 6, CLIP_DRIFT = 0.25, probeCx = null;
    function keyGl() {
      if (glKey !== null) return glKey;
      glKey = false;
      try {
        var cv = document.createElement('canvas'), gl = cv.getContext('webgl', { premultipliedAlpha: true, preserveDrawingBuffer: false }); if (!gl) return glKey;
        var sh = function (type, src) { var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
        var pr = gl.createProgram();
        gl.attachShader(pr, sh(gl.VERTEX_SHADER, 'attribute vec2 p;varying vec2 v;void main(){v=vec2((p.x+1.0)/2.0,(1.0-p.y)/2.0);gl_Position=vec4(p,0.0,1.0);}'));
        gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, 'precision mediump float;uniform sampler2D t;varying vec2 v;void main(){vec4 c=texture2D(t,v);float g=c.g,mx=max(c.r,c.b),dom=g-mx,a=1.0;' +      // the key of keyOut above, the same numbers
          'if(g>0.3529&&dom>0.1412)a=clamp(1.0-(dom-0.1412)/0.2745,0.0,1.0);if((a>0.0&&a<1.0)||dom>0.0549)g=min(g,mx+0.0314);gl_FragColor=vec4(c.r*a,g*a,c.b*a,a);}'));
        gl.linkProgram(pr); if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error('link'); gl.useProgram(pr);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        var loc = gl.getAttribLocation(pr, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
        gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
        [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach(function (k) { gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE); });
        [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER].forEach(function (k) { gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR); });
        cv.addEventListener('webglcontextlost', function () { glKey = null; });          // a phone takes the context back: a new one is made at the next frame
        glKey = { cv: cv, gl: gl };
      } catch (e) { glKey = false; }
      return glKey; }
    function keyVideo(c) {      // the video's current frame, keyed, into the clip's own canvas
      var v = c.v, w = v.videoWidth, h = v.videoHeight, cv = c.cv, x = c.cx, k = keyGl();
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      x.clearRect(0, 0, w, h);
      if (k && !k.gl.isContextLost()) {
        var gl = k.gl; if (k.cv.width !== w || k.cv.height !== h) { k.cv.width = w; k.cv.height = h; }
        gl.viewport(0, 0, w, h); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, v); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); x.drawImage(k.cv, 0, 0); return; }
      x.drawImage(v, 0, 0, w, h);       // no WebGL: the same key, pixel by pixel
      var d = x.getImageData(0, 0, w, h), p = d.data;
      for (var i = 0; i < p.length; i += 4) { var r = p[i], gr = p[i + 1], b = p[i + 2], dom = gr - Math.max(r, b), a = 255; if (gr > 90 && dom > 36) a = Math.round(255 * clamp(1 - (dom - 36) / 70, 0, 1)); if (a > 0 && a < 255 || dom > 14) p[i + 1] = Math.min(gr, Math.max(r, b) + 8); p[i + 3] = a; }
      x.putImageData(d, 0, 0); }
    function clipFail(c) {
      if (c.dead) return; c.dead = true; clipsFailed += 1; try { c.v.pause(); } catch (e) { /* already stopped */ }
      if (clipsSaid || !document.body) return; clipsSaid = true;
      var lang = (document.documentElement.lang || 'he').slice(0, 2), n = document.createElement('div'); n.id = 'clipnote';
      n.textContent = { en: 'The motion videos cannot play on this device: still pictures are shown.', ar: 'مقاطع الحركة لا تعمل على هذا الجهاز: تُعرض الصور.' }[lang] || 'סרטוני התנועה לא רצים במכשיר הזה: מוצגות תמונות.';
      n.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);top:calc(env(safe-area-inset-top) + 64px);max-width:86vw;padding:6px 12px;border-radius:10px;background:rgba(10,14,30,.82);color:#fff;font:13px system-ui,sans-serif;text-align:center;pointer-events:none;z-index:9';
      document.body.appendChild(n); setTimeout(function () { n.remove(); }, 6000); }
    function clipDrawn(v) {      // a phone may say it has a frame before it can draw one (a blank or black picture): every real frame of a clip shows its green ground
      if (!probeCx) { var cv = document.createElement('canvas'); cv.width = cv.height = 8; probeCx = cv.getContext('2d', { willReadFrequently: true }); }
      probeCx.clearRect(0, 0, 8, 8); probeCx.drawImage(v, 0, 0, 8, 8);
      var p = probeCx.getImageData(0, 0, 8, 8).data;
      for (var i = 0; i < p.length; i += 4) if (p[i + 3] > 200 && p[i + 1] > 90 && p[i + 1] - Math.max(p[i], p[i + 2]) > 36) return true;
      return false; }
    function clipSeek(c, t) { c.v.currentTime = t; c.sought = true; }
    function clipPlay(c) {
      var p; try { p = c.v.play(); } catch (e) { clipFail(c); return; }
      if (p && p.catch) p.catch(function (e) { if (e && e.name === 'NotAllowedError') c.blocked = true; else if (e && e.name !== 'AbortError') clipFail(c); });      // AbortError: we paused it ourselves
    }
    function clipMake(d) {
      var path = d.clip.path; if (clips[path] || typeof document === 'undefined' || !document.body) return;
      var v = document.createElement('video'); v.muted = true; v.defaultMuted = true; v.playsInline = true; v.preload = 'auto'; v.loop = !!d.loop;
      ['muted', 'playsinline', 'webkit-playsinline', 'aria-hidden'].forEach(function (a) { v.setAttribute(a, a === 'aria-hidden' ? 'true' : ''); });
      v.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0.01;pointer-events:none';
      var cv = document.createElement('canvas'), c = { v: v, cv: cv, cx: cv.getContext('2d', { willReadFrequently: false }), dead: false, blocked: false, owner: null, t0: null, used: -9, at: -1, keyed: false, seen: false, sought: false, last: -1, wait: 0, seeks: 0, plays: 0, still: 0, gt: null };
      v.addEventListener('error', function () { clipFail(c); });
      v.src = path; document.body.appendChild(v); v.load(); clips[path] = c; }
    function clipDrop(d) { var c = d && d.clip && clips[d.clip.path]; if (!c) return; delete clips[d.clip.path]; try { c.v.pause(); c.v.removeAttribute('src'); c.v.load(); c.v.remove(); } catch (e) { /* gone */ } }
    function clipUnlock() {      // a touch or a key: a phone that would not start a video by itself (low power mode) now may
      Object.keys(clips).forEach(function (k) { var c = clips[k]; if (c.dead || !c.blocked) return; c.blocked = false; var p = c.v.play(); if (p && p.then) p.then(function () { if (c.used < g.frames - 1) { c.v.pause(); c.v.currentTime = 0; } }, function (e) { if (e && e.name === 'NotAllowedError') c.blocked = true; }); }); }
    if (VIDEO_ON && typeof window.addEventListener === 'function') ['pointerdown', 'touchend', 'keydown'].forEach(function (n) { window.addEventListener(n, clipUnlock, { capture: true, passive: true }); });
    function clipFrame(role, d, tr, key, t0) {      // the keyed canvas to draw for this character, or null: draw the strip
      var c = d.clip && clips[d.clip.path]; if (!c || c.dead || frozen || passive) return null;
      if (c.owner !== key && c.used >= g.frames - 1) return null;           // another character of this role holds it this frame: it shows its strip
      var v = c.v, dur = d.clip.s, since = Math.max(0, g.time - t0), want = d.loop ? since % dur : Math.min(since, dur);
      var fresh = c.owner !== key || c.t0 !== t0 || c.used < g.frames - 1;
      c.owner = key; c.used = g.frames; c.role = role;
      if (fresh) { c.t0 = t0; c.still = 0; c.at = -1; if (v.readyState && Math.abs(v.currentTime - want) > 0.08) { clipSeek(c, want); c.keyed = false; } if (d.loop || want < dur) clipPlay(c); }
      var dt = 0;       // the game time this frame added while the clip was on the screen
      if (c.gt === g.time) c.still += 1; else { if (!fresh) dt = Math.min(0.1, Math.max(0, g.time - c.gt)); c.still = 0; c.gt = g.time; }
      var moved = !v.paused && !v.seeking && v.readyState >= 2 && !c.sought && v.currentTime !== c.last;       // the video went on by ITSELF: a place we sought it to is not progress
      if (!v.seeking) { c.last = v.currentTime; c.sought = false; }
      var over = !d.loop && since >= dur;
      if (c.still > CLIP_STILL) { if (!v.paused) v.pause(); }                        // the game stands still (a pause, a hit that freezes it): so does the video
      else if (!over && v.paused && !c.blocked && !fresh) { c.plays += 1; clipPlay(c); }
      if (!over && !c.blocked && c.still === 0 && (c.seen || v.readyState >= 2)) c.wait += dt;
      if (v.readyState >= 2 && !v.seeking) {
        var off = Math.abs(v.currentTime - want); if (d.loop) off = Math.min(off, dur - off);
        if (!over && off > CLIP_DRIFT) { c.seeks += 1; clipSeek(c, want); }           // the game's clock and the video's parted (a slow phone, slow motion): the game's is the true one
        if (v.currentTime !== c.at || !c.keyed) {
          try { if (c.keyed || clipDrawn(v)) { keyVideo(c); c.at = v.currentTime; c.keyed = true; c.seen = true; } } catch (e) { clipFail(c); return null; }
        }
      }
      if (moved && c.keyed) { c.wait = 0; c.seeks = 0; c.plays = 0; }
      if (c.wait > CLIP_STALL_S || c.seeks > CLIP_SEEKS || c.plays > CLIP_PLAYS) { clipFail(c); return null; }      // it stands, or only our seeks and retries move it: the strip, and the screen says so
      if (c.blocked) return null;
      return c.keyed ? c.cv : null; }
    function clipSweep() {      // after a frame is drawn: a video nobody drew stops and goes back to its first frame, ready for the next press
      Object.keys(clips).forEach(function (k) { var c = clips[k]; if (c.used >= g.frames - 1 || c.owner === null || frozen) return; c.owner = null; try { if (!c.v.paused) c.v.pause(); if (c.v.readyState) clipSeek(c, 0); } catch (e) { /* not loaded yet */ } c.keyed = false; }); }
    function drawMotion(c, role, state, x, y, h, o) {
      var k = o && o.id !== undefined ? role + '#id:' + o.id : role + '#m' + (callIdx[role + '#m'] = (callIdx[role + '#m'] || 0) + 1), tr = motionTrack[k], auto = !state;
      if (!tr) { tr = { x: x, y: y, moved: -9, face: 1, step: g.steps, state: state, t0: g.time }; if (!passive) motionTrack[k] = tr; }
      else if (!passive && g.steps !== tr.step) {
        var mx = x - tr.x, my = y - tr.y;
        tr.dd = Math.hypot(mx, my); tr.ddt = tr.st0 === undefined ? 0 : g.time - tr.st0; tr.st0 = g.time;          // games plan 2א: the ground this step covered, and its time
        if (Math.abs(mx) + Math.abs(my) > 0.25) { tr.moved = g.time; if (Math.abs(mx) > 0.25) { tr.face = (mx < 0) ? -1 : 1; } }
        tr.x = x; tr.step = g.steps; tr.y = y; }
      var by = motionImgs[role], st = motionName(by, state || (g.time - tr.moved < 0.2 ? 'walk' : 'idle'));
      if (tr.state && tr.state !== st && (st === 'idle' || st === 'walk' || st === 'run') && motionRuns(by, tr.state, g.time - tr.t0)
          && (st === 'idle' || g.time - tr.t0 < MOVING_HOLD_S)) st = tr.state;      // a strike, a blow taken or a move is not carried across the ground: once the character walks on, it is shown briefly and left
      if (tr.state !== st) { tr.state = st; tr.t0 = g.time; }
      if (o && typeof o.since === 'number' && isFinite(o.since) && o.since !== tr.since) { tr.since = o.since; tr.t0 = o.since; }          // the same motion started again (a second strike in a row): the game says when
      if (ROSTER) wantMotions(role, [st, 'idle']);
      var m = motionOf(role, st); if (!m) return false;
      var e = m.e, d = e.d, i = (d.loop || !m.own) ? (d.pp ? (function (j) { return j < d.frames ? j : 2 * (d.frames - 1) - j; })(Math.floor(g.time * d.fps) % Math.max(1, 2 * (d.frames - 1))) : Math.floor(g.time * d.fps) % d.frames) : Math.min(d.frames - 1, Math.floor((g.time - tr.t0) * d.fps));      // a motion that plays once holds its last frame; the stand-in (idle) loops
      // Games plan 2א (2026-12-30): a walk or a run played by the game clock slid on the ground whenever the character was faster or slower than the clip was drawn (measured in Chromium: the
      // planted foot moved 0.34, 0.17 and 1.16 of the character's height over one cycle at 95, 190 and 380 units a second). Its frame now follows the ground covered: one cycle is STRIDE of
      // its drawn height, so the planted foot stays where it is at any speed. A character the game shows walking where it stands (a runner whose world scrolls) still walks by the clock.
      // While it moves the strip is drawn, not the motion's clip (a clip plays at its own pace); where it stands its clip plays. Only games with motions reach it (the owner's video flag).
      var ground = !passive && m.own && (st === 'walk' || st === 'run') && d.loop && !d.pp && h > 0;
      if (ground) { if (tr.pstep !== tr.step) { tr.pstep = tr.step; tr.phase = (tr.phase || 0) + (tr.dd > 0.25 ? tr.dd / ((d.stride || STRIDE[st]) * h) : (tr.ddt || 0) * d.fps / d.frames); }
        i = Math.floor((tr.phase || 0) * d.frames) % d.frames; if (tr.dd > 0.25) d = Object.assign({}, d, { clip: null }); }
      var hh = h * d.src_h / (d.ref_h || motionRef(role)), dw = hh * d.fw / d.fh, face = (o && o.face === -1) ? -1 : (o && o.face === 1) ? 1 : tr.face, oy = o && o.center ? hh / 2 : 0;
      var film = d.clip && m.own ? clipFrame(role, d, tr, k, tr.t0) : null;
      if (mirrored(role)) face = -face;
      if (film) {          // the motion's own video, over the same box as its strip
        var bx = d.clip.box, left = -dw * (d.ax == null ? 0.5 : d.ax);
        c.save(); c.translate(x, y + oy); c.scale(face, 1);
        try { film.__motionRole = role; c.drawImage(film, left + bx[0] * dw, -hh + bx[1] * hh, bx[2] * dw, bx[3] * hh); } finally { c.restore(); }
        use(role).animated += 1; return true; }
      c.save(); c.translate(x, y + oy); c.scale(face, 1);
      try { c.drawImage(e.im, i * d.fw, 0, d.fw, d.fh, -dw * (d.ax == null ? 0.5 : d.ax), -hh, dw, hh); } finally { c.restore(); }
      use(role).animated += 1; return true; }
    // What a motion is, for a game that times itself by it: { frames, fps, seconds, loop, hit (the frame of a strike's contact, or null), hitAt (seconds after the motion began), own } or null
    g.motionInfo = function (role, state) { if (motionImgs[role]) state = motionName(motionImgs[role], state); var by0 = ROSTER && motionImgs[role], m = by0 ? (by0[state] ? { e: by0[state], own: true } : by0.idle ? { e: by0.idle, own: false } : null) : motionOf(role, state); if (!m) return null; var d = m.e.d; return { frames: d.frames, fps: d.fps, seconds: d.frames / d.fps, loop: !!d.loop, hit: d.hit == null ? null : d.hit, hitAt: d.hit == null ? null : d.hit / d.fps, own: !!m.own }; };
    var photoDraws = 0, heroDraws = 0, stageDraws = 0, rawDraw = c2.drawImage;     // counted so the probe can tell a picture it was given from one the game never shows
    // A hero or backdrop draw counts as USED only if it is really seen: the part of the drawn rectangle that lands on the canvas is at least minH of the canvas height (the hero:
    // 5%) and minW of its width (a stage background: half). A hero drawn one unit tall at (-5000, -5000), or a backdrop drawn 4 px wide, is not in the game whatever its draw count.
    function seen(a, minH, minW) {
      var n = a.length, dx, dy, dw, dh, m; if (n >= 9) { dx = a[5]; dy = a[6]; dw = a[7]; dh = a[8]; } else if (n >= 5) { dx = a[1]; dy = a[2]; dw = a[3]; dh = a[4]; } else { dx = a[1]; dy = a[2]; dw = a[0].width; dh = a[0].height; }
      if (![dx, dy, dw, dh].every(isFinite)) return false;
      try { m = c2.getTransform(); } catch (e) { return false; }
      var xs = [], ys = [], cs = [[dx, dy], [dx + dw, dy], [dx, dy + dh], [dx + dw, dy + dh]], i, p;
      for (i = 0; i < 4; i++) { p = m.transformPoint({ x: cs[i][0], y: cs[i][1] }); xs.push(p.x); ys.push(p.y); }
      var cw = c2.canvas.width, ch = c2.canvas.height;
      var vw = Math.min(cw, Math.max.apply(null, xs)) - Math.max(0, Math.min.apply(null, xs)), vh = Math.min(ch, Math.max.apply(null, ys)) - Math.max(0, Math.min.apply(null, ys));
      return vw > 0 && vh > 0 && vh >= minH * ch && vw >= minW * cw; }
    c2.drawImage = function (im) { if (g.photos.indexOf(im) >= 0) photoDraws += 1; else if (im === heroKeyed) { if (seen(arguments, 0.05, 0.01)) heroDraws += 1; } else if (stageImgs.indexOf(im) >= 0) { if (!c2.__backdrop) ownStage = true; if (seen(arguments, 0, 0.5)) stageDraws += 1; } else if (im && im.__role && spriteImgs[im.__role] === im) { if (seen(arguments, 0.015, 0.005)) use(im.__role).draws += 1; } else if (im && (im.__sheetRole || im.__motionRole)) { if (seen(arguments, 0.015, 0.005)) use(im.__sheetRole || im.__motionRole).draws += 1; } var live = stageImgs.length && liveVids ? liveFor(im) : null; if (live) { var a = Array.prototype.slice.call(arguments); a[0] = live; if (a.length >= 9) { var kx = live.videoWidth / im.naturalWidth, ky = live.videoHeight / im.naturalHeight; a[1] *= kx; a[2] *= ky; a[3] *= kx; a[4] *= ky; } return rawDraw.apply(c2, a); } return rawDraw.apply(c2, arguments); };
    if (window.__art) { var drawCounted = c2.drawImage; c2.drawImage = function () { var r = drawCounted.apply(c2, arguments); maskPicture(arguments); return r; }; }
    function spriteStats() { var roles = {}, names = Object.keys(spriteImgs).concat(Object.keys(spriteUse).filter(function (r) { return !spriteImgs[r]; })), drawn = 0;
      names.forEach(function (r) { var u = use(r); roles[r] = { declared: !!spriteImgs[r], loaded: ready(spriteImgs[r]), draws: u.draws, fallback: u.fallback, loading: u.loading, animated: u.animated, sheets: Object.keys(sheetImgs[r] || {}), kind: (ART.kinds || {})[r] || null }; if (spriteImgs[r] && u.draws) drawn += 1; });
      return { declared: Object.keys(spriteImgs).length, loaded: Object.keys(spriteImgs).filter(function (r) { return ready(spriteImgs[r]); }).length, drawn: drawn, roles: roles }; }
    var rawFillText = c2.fillText, rawStrokeText = c2.strokeText;
    // A drawn string with a counter AND a step word is kept for the probe (at most 60 different ones; one more sets counterOverflow, which the probe reports: it is never dropped silently).
    function textArgs(a) { var args = Array.prototype.slice.call(a); if (typeof args[0] === 'string') { args[0] = isolate(args[0]); if ((args[0].indexOf(LRI) >= 0 || WORD_COUNTER_RE.test(args[0])) && STEP_RE.test(args[0]) && !counterTexts[args[0]]) { if (Object.keys(counterTexts).length < 60) counterTexts[args[0]] = 1; else counterOverflow = true; } } return args; }
    // What the game DRAWS that looks like a control (a labelled circle, a joystick's two circles, an arrow glyph) in the lower part of the screen, recorded each frame in screen pixels:
    // the probe presses those spots with a real finger and asks whether anything the game declared moved. The kit's own on-screen controls are DOM, not canvas, so they never appear here.
    var drawnArcs = [], drawnTexts = [], drawnNow = [], ARROWS = /^[\s◀▶▲▼◄►▴▾←→↑↓⬅➡⬆⬇⏴⏵‹›<>^vV]+$/, rawArc = c2.arc;
    function screenPoint(x, y) { try { var m = c2.getTransform(), p = m.transformPoint({ x: x, y: y }); return { x: p.x / view.dpr, y: p.y / view.dpr, k: Math.hypot(m.a, m.b) / view.dpr }; } catch (e) { return null; } }
    c2.arc = function (x, y, r, a0, a1) { if (drawnArcs.length < 300 && isFinite(x + y + r) && Math.abs(a1 - a0) >= 6) { var p = screenPoint(x, y); if (p) drawnArcs.push({ x: p.x, y: p.y, r: r * p.k }); } return rawArc.apply(c2, arguments); };
    function noteText(a) { if (drawnTexts.length < 300 && typeof a[0] === 'string' && isFinite(a[1] + a[2])) { var p = screenPoint(a[1], a[2]); if (p) drawnTexts.push({ x: p.x, y: p.y, t: a[0].trim() }); }
      if (!kitText && g.status === 'playing' && typeof a[0] === 'string' && a[0].trim() && isFinite(a[1] + a[2])) noteTextRect(a); }
    // The box of every string the GAME draws while it plays (not the kit's own HUD and floating numbers), in screen CSS pixels, taken from measureText and the transform of that moment: what the
    // probe compares with the HUD box and the pause and sound buttons (hud_overlap). One entry per string and place (a fill and its stroke are one), at most 120, cleared when a play begins.
    var kitText = 0, textRects = {}, textRectsN = 0, figures = { count: 0, maxPx: 0 };
    function noteTextRect(a) {
      var p = screenPoint(a[1], a[2]); if (!p || textRectsN >= 120) return;
      var key = a[0] + '|' + Math.round(p.x) + ',' + Math.round(p.y); if (textRects[key]) return;
      try { var m = c2.measureText(a[0]); if (!(m.width > 0)) return;
        textRects[key] = { t: a[0].replace(/[\u2066-\u2069]/g, '').trim().slice(0, 40), x0: p.x - m.actualBoundingBoxLeft * p.k, x1: p.x + m.actualBoundingBoxRight * p.k, y0: p.y - m.actualBoundingBoxAscent * p.k, y1: p.y + m.actualBoundingBoxDescent * p.k }; textRectsN += 1;
      } catch (e) { /* a context that cannot measure: nothing is recorded, never a false finding */ } }
    // The tallest figure the game draws with the art library (a character, a sprite, the hero), in screen pixels: a figure the size of a thumbnail on a phone is what the owner called "too small".
    function noteFigure(c, h) { try { var m = c.getTransform(), px = h * Math.hypot(m.a, m.b) / view.dpr; if (g.status === 'playing' && isFinite(px)) { figures.count += 1; if (px > figures.maxPx) figures.maxPx = px; } } catch (e) { /* no transform: not counted */ } }
    (function () { var AR = window.StudioArt, rawChar = AR.character, rawSprite = AR.sprite;
      AR.character = function (c, x, y, o) { noteFigure(c, 100 * ((o && +o.scale) || 1)); return rawChar.apply(this, arguments); };
      AR.sprite = function (c, img, x, y, h) { if (img) noteFigure(c, +h); return rawSprite.apply(this, arguments); }; })();      // a sprite call with no picture draws nothing and is not a figure
    c2.fillText = function () { return rawFillText.apply(c2, textArgs(arguments)); };
    c2.strokeText = function () { return rawStrokeText.apply(c2, textArgs(arguments)); };
    var isolatedFill = c2.fillText, isolatedStroke = c2.strokeText;          // the two wrappers above, which isolate counters; these two only note where a text is drawn
    c2.fillText = function () { noteText(arguments); return isolatedFill.apply(c2, arguments); };
    c2.strokeText = function () { noteText(arguments); return isolatedStroke.apply(c2, arguments); };
    // Depth layers (omni_prod/game_layers.py, OMNI_GAME_DEPTH): ART.layers[i] = { mid, near } of stage i, or null. The stage's picture is the FAR layer. The mid one is drawn right over it, standing on
    // the far edge of the walkway, at a speed between the picture's and the world's; the near one is drawn over the game, along the bottom of the screen, faster than the world. A stage whose two pictures
    // are not both loaded is drawn flat, as without them. The game's code does nothing for it: Studio.art.backdrop calls g.depthMid, render() calls depthNear.
    // The near layer never covers the game: `low` is the bottom of the lowest thing the game drew in this frame (pictures, texts, rectangles, filled and stroked paths, their shadows, putImageData;
    // not the stage's own picture and not a see-through wash over the whole screen, or a fill the backdrop paints over). The layer starts under it, at once, stays there NEAR_HOLD steps and comes back up slowly (counted in steps, so a replay that draws on the same steps gives the same picture); it is
    // not drawn when less than NEAR_LEAST is left, and not over the kit's own screens (the choice of a fighter), which are not the game's drawing. A path given as a Path2D cannot be measured: no near
    // layer in that frame.
    var DEPTH_MID = 0.35, DEPTH_NEAR = 1.3, NEAR_LEAST = 0.02, NEAR_RISE = 0.25, NEAR_HOLD = 90, layers = (ART.layers || []).map(function (l) {
      if (!l) return null; var out = {}; ['mid', 'near'].forEach(function (k) { if (!l[k]) return; var im = new Image(); im.src = l[k].path; out[k] = { im: im, h: l[k].h }; }); return out; });
    function depthReady(l) { return ['mid', 'near'].every(function (k) { return !l[k] || ready(l[k].im); }); }        // every layer the stage declares (one, or both)
    var depthOn = layers.some(function (l) { return !!l; }), depthNow = null, depthLow = 0, nearTrack = null, depthLast = null, depthPath = null, depthMost = 0, depthSeen = false;
    function depthReach(box, x0, y0, x1, y1) {        // grows box ([left, top, right, bottom] of the screen, in world units) by a rectangle of the current transform
      var m = c2.getTransform();
      for (var i = 0; i < 4; i++) { var x = i % 2 ? x1 : x0, y = i > 1 ? y1 : y0, sx = (m.a * x + m.c * y + m.e - screenM.e) / screenM.a, sy = (m.b * x + m.d * y + m.f - screenM.f) / screenM.d;
        if (!isFinite(sx + sy)) return; box[0] = Math.min(box[0], sx); box[1] = Math.min(box[1], sy); box[2] = Math.max(box[2], sx); box[3] = Math.max(box[3], sy); } }
    function depthBox() { return [Infinity, Infinity, -Infinity, -Infinity]; }
    function depthLand(b) {
      if (!(b[2] > 0 && b[0] < g.W && b[3] > 0 && b[1] < g.H)) return;                                             // off the screen, or nothing
      depthLow = Math.max(depthLow, b[3]); }
    function depthShade(b) {        // grows box by the shadow the canvas casts: its offset and blur are pixels of the canvas, the transform does not turn or scale them
      var dx = c2.shadowOffsetX, dy = c2.shadowOffsetY, r = c2.shadowBlur, a = Math.abs(screenM.a), d = Math.abs(screenM.d); if (!(dx || dy || r) || !alpha(c2.shadowColor)) return;
      b[0] = Math.min(b[0], b[0] + (dx - r) / a); b[1] = Math.min(b[1], b[1] + (dy - r) / d); b[2] = Math.max(b[2], b[2] + (dx + r) / a); b[3] = Math.max(b[3], b[3] + (dy + r) / d); }
    function depthTake(b, wash) {      // wash: a fill. Over the whole screen it is not a thing to stand clear of when the backdrop is still to come and paints over it, or when it is see-through
      if (wash && (!depthNow || tint()) && b[0] <= g.W * 0.01 && b[2] >= g.W * 0.99 && b[1] <= g.H * 0.01 && b[3] >= g.H * 0.99) return;
      depthShade(b); depthLand(b); }
    function depthPut(a) {        // putImageData writes pixels of the canvas: no transform, no shadow; only its dirty rectangle, when one is given
      var data = a[0]; if (!data) return; var x = 0, y = 0, w = data.width, h = data.height;
      if (a.length > 3) { x = Math.trunc(a[3]); y = Math.trunc(a[4]); w = Math.trunc(a[5]); h = Math.trunc(a[6]); if (w < 0) { x += w; w = -w; } if (h < 0) { y += h; h = -h; }
        if (x < 0) { w += x; x = 0; } if (y < 0) { h += y; y = 0; } w = Math.min(w, data.width - x); h = Math.min(h, data.height - y); }
      if (!(w > 0 && h > 0)) return; var left = Math.trunc(a[1]) + x - screenM.e, top = Math.trunc(a[2]) + y - screenM.f;
      depthLand([left / screenM.a, top / screenM.d, (left + w) / screenM.a, (top + h) / screenM.d]); }
    function depthPen() { var m = c2.getTransform(); return c2.lineWidth / 2 * Math.hypot(m.b, m.d) / Math.abs(screenM.d); }      // half of the line that is about to be drawn, on the screen
    function depthNote(x0, y0, x1, y1, wash, pen) { var b = depthBox(); depthReach(b, x0, y0, x1, y1); b[3] += pen || 0; depthTake(b, wash); }
    function strip(im, pan, y, w, h) {       // side by side across the screen: the picture, its mirror, and so on (as Studio.art.backdrop)
      for (var k = Math.floor(pan / w); k * w - pan < g.W; k++) { var x = k * w - pan; c2.save(); c2.translate(k % 2 === 0 ? x : x + w, y); if (k % 2 !== 0) c2.scale(-1, 1); rawDraw.call(c2, im, 0, 0, w, h); c2.restore(); } }
    if (depthOn) {
      g.depthMid = function (c, img, o) {
        var i = stageImgs.indexOf(img), l = layers[i]; depthNow = null;
        if (c !== c2 || !l || !depthReady(l)) return;
        var world = g.cam.x || o.camX, walks = ART.walk || [], w = walks[i], pan = o.pan + (world - o.pan) * DEPTH_MID;      // between the picture, wherever the game moved it, and the world
        if (l.mid) { var h = o.h * l.mid.h; strip(l.mid.im, pan, o.y0 + o.h * (w ? w.walk_top : 0.67) - h, o.w, h); }
        if (codeDrawing) depthNow = { stage: i, world: world, w: o.w, h: o.h, far: o.pan, mid: pan }; };
      // The measuring below only looks, and only while the game draws and until something reaches the bottom of the screen: every call goes on to the canvas as it came.
      var watch = function (name, look) { var was = c2[name]; if (!was) return; c2[name] = function () { if (codeDrawing && screenM && depthLow < g.H) look(arguments); return was.apply(c2, arguments); }; };
      var inPath = function (x0, y0, x1, y1) { depthReach(depthPath = depthPath || depthBox(), x0, y0, x1, y1); };
      var painted = function (pad) { return function (a) { if (a[0] && typeof a[0] === 'object') { depthLow = g.H; return; } if (!depthPath) return;
        var b = depthPath.slice(); if (pad) b[3] += depthPen(); depthTake(b, !pad); }; };
      var words = function (a, pen) { var m = c2.measureText(String(a[0])); depthNote(a[1] - m.actualBoundingBoxLeft, a[2] - m.actualBoundingBoxAscent, a[1] + m.actualBoundingBoxRight, a[2] + m.actualBoundingBoxDescent, false, pen); };
      watch('beginPath', function () { depthPath = null; });
      watch('putImageData', depthPut);
      ['moveTo', 'lineTo', 'quadraticCurveTo', 'bezierCurveTo'].forEach(function (n) { watch(n, function (a) { for (var i = 0; i + 1 < a.length; i += 2) inPath(a[i], a[i + 1], a[i], a[i + 1]); }); });
      watch('arcTo', function (a) { inPath(a[0], a[1], a[2], a[3]); });
      ['rect', 'roundRect'].forEach(function (n) { watch(n, function (a) { inPath(a[0], a[1], a[0] + a[2], a[1] + a[3]); }); });
      watch('arc', function (a) { inPath(a[0] - a[2], a[1] - a[2], a[0] + a[2], a[1] + a[2]); });
      watch('ellipse', function (a) { var r = Math.max(a[2], a[3]), rx = a[4] ? r : a[2], ry = a[4] ? r : a[3]; inPath(a[0] - rx, a[1] - ry, a[0] + rx, a[1] + ry); });
      watch('fill', painted(false)); watch('stroke', painted(true));
      watch('fillRect', function (a) { depthNote(a[0], a[1], a[0] + a[2], a[1] + a[3], true); }); watch('strokeRect', function (a) { depthNote(a[0], a[1], a[0] + a[2], a[1] + a[3], false, depthPen()); });
      watch('fillText', function (a) { words(a, 0); }); watch('strokeText', function (a) { words(a, depthPen()); });
      watch('drawImage', function (a) { var i = stageImgs.indexOf(a[0]); if (i >= 0) { if (layers[i] && g.status !== 'title') depthSeen = true; return; } var q = a.length >= 9 ? 5 : 1; depthNote(a[q], a[q + 1], a[q] + (a.length >= 5 ? a[q + 2] : a[0].width), a[q + 1] + (a.length >= 5 ? a[q + 3] : a[0].height)); });
    }
    function depthNear() {
      var d = depthNow; if (!d || g.status === 'title') return;
      var l = layers[d.stage].near; if (!l) { depthLast = { stage: d.stage, far: d.far, mid: d.mid, near: null, low: depthLow, top: g.H, shown: false }; return; }
      var h = d.h * l.h, top = Math.max(g.H - h, depthLow, g.groundY(d.stage, 0.5, g.H * 0.81)), t = nearTrack, held = g.steps;      // never above the middle of the walkway either
      if (t && t.stage === d.stage && t.top > top) {        // room again: it waits, then rises
        held = t.held; top = Math.max(top, t.top - g.H * NEAR_RISE * Math.max(0, g.steps - Math.max(t.step, held + NEAR_HOLD)) / 60); }
      if (!passive) nearTrack = { stage: d.stage, top: top, step: g.steps, held: held };
      var shown = g.H - top >= g.H * NEAR_LEAST, pan = d.world * DEPTH_NEAR;
      if (shown) { c2.save(); c2.setTransform(screenM); c2.globalAlpha = 1; strip(l.im, pan, top, d.w, h); c2.restore(); depthMost = Math.max(depthMost, 1 - top / g.H); }
      depthLast = { stage: d.stage, far: d.far, mid: d.mid, near: pan, low: depthLow, top: top, shown: shown }; }
    function findDrawnControls() {
      var out = [], low = view.ch * 0.4;
      drawnArcs.forEach(function (a, i) {
        if (a.r < 16 || a.r > 130 || a.y < low) return;
        var label = drawnTexts.filter(function (t) { return Math.abs(t.x - a.x) <= a.r && Math.abs(t.y - a.y) <= a.r && t.t.length > 0 && t.t.length <= 3; })[0];
        var twin = drawnArcs.some(function (b, j) { return j !== i && Math.hypot(b.x - a.x, b.y - a.y) <= 3 && b.r < a.r * 0.8 && b.r > a.r * 0.25; });
        if (label || twin) out.push({ x: a.x, y: a.y, r: a.r, kind: twin ? 'stick' : (ARROWS.test(label.t) ? 'arrow' : 'button'), label: label ? label.t : '' }); });
      drawnTexts.forEach(function (t) { if (t.y >= low && t.t.length <= 3 && ARROWS.test(t.t) && !out.some(function (o) { return Math.hypot(o.x - t.x, o.y - t.y) <= o.r; })) out.push({ x: t.x, y: t.y, r: 30, kind: 'arrow', label: t.t }); });
      var seenAt = {}; return out.filter(function (o) { var k = Math.round(o.x / 8) + ',' + Math.round(o.y / 8); if (seenAt[k]) return false; seenAt[k] = 1; return true; }).slice(0, 6); }
    var input = { x: 0, y: 0, left: false, right: false, up: false, down: false, action: false, action2: false, action3: false, action4: false,
                  pointer: { x: 0, y: 0, down: false, justDown: false, justUp: false, dx: 0, dy: 0, id: null }, swipe: null };
    var held = {}, edge = {}, stick = { on: false, ox: 0, oy: 0, x: 0, y: 0 }, reads = 0;
    input.pressed = function (n) { return !!edge[n]; };
    g.input = input;
    // OMNI_GAME_BUTTONS (window.__ownMotions): what the game asked the PLAYER's character to do in this play, so that the probe judges a button by the motion it was asked for, not by pixels.
    var OWN = window.__ownMotions === true, motionsAsked = [];
    g.ownMotions = OWN;
    function askedNow(by, word, own, shown) { if (OWN && motionsAsked.length < 400 && !motionsAsked.some(function (r) { return r.by === by && r.w === word; })) motionsAsked.push({ by: by, w: word, own: own, m: shown || null }); }
    // What Studio.actor and Studio.foes ask: is this actor the player's, and where may a fighter stand so that no button covers him (only while opponents are still in the fight, and only where
    // the controls stand at the sides: a phone held sideways). It follows the camera.
    var fightAt = -1;
    g.isPlayer = function (actor) { return !actor.foe && (actor.role === 'hero' || tracked.some(function (t) { return t.o === actor; })); };
    g.noteFight = function () { fightAt = g.time; };
    var struck = null;          // the word of the player's last strike ('heavy' for a fighter the game asked to be slow), for the probe
    g.noteStrike = function (word) { struck = word; };
    g.keepIn = function (actor) {
      if (fightAt < 0 || g.time - fightAt > 0.1 || !(actor.foe || g.isPlayer(actor))) return null;
      var safe = g.safe, z = g.cam.zoom || 1, half = 0.15 * (actor.limits.tall || 0); if (!(safe.left > 0 || safe.right > 0)) return null;
      var left = g.cam.x + safe.left / z + half, right = g.cam.x + (g.W - safe.right) / z - half;
      return right - left > Math.max(120, 6 * half) ? { left: left, right: right } : null; };
    g.noteAct = function (actor, word, found) { if (actor.role === 'hero' || tracked.some(function (t) { return t.o === actor; })) askedNow('actor', word, found.own, found.own ? (motionImgs[actor.role] ? motionName(motionImgs[actor.role], found.state) : found.state) : null); };          // `shown`: the video that plays ("attack" may be the video of the punch)
    // ---- what the game declares so the probe can check the REAL game and not the kit: the playing area (g.play = {x, y, w, h} in world units: the pitch, the arena, the board)
    // and the things the player moves (g.track(obj, ['x', 'y']): the player, the ball, the aim). Both are emptied before every play; init, update or draw sets them again.
    var tracked = [];
    g.play = null;
    g.track = function (obj, fields) {
      if (!obj || typeof obj !== 'object') fail('g.track(obj, fields): obj must be the object the player moves (the player, the ball, the aim)');
      var f = fields === undefined ? ['x', 'y'] : fields;
      if (!Array.isArray(f) || !f.length || f.length > 6 || f.some(function (k) { return typeof k !== 'string' || typeof obj[k] !== 'number'; })) fail('g.track(obj, fields): fields must be 1-6 names of numeric fields that obj has now (default x and y)');
      if (tracked.length >= 8) fail('g.track: at most 8 objects');
      if (!tracked.some(function (t) { return t.o === obj; })) tracked.push({ o: obj, f: f.slice() });
      return obj; };
    function declaredNow() {
      var P = g.play, play = null;
      if (P && typeof P === 'object' && [P.x, P.y, P.w, P.h].every(function (v) { return typeof v === 'number' && isFinite(v); })) play = { x: P.x, y: P.y, w: P.w, h: P.h };
      return { play: play, playRaw: P === null || P === undefined ? null : String(typeof P), tracked: tracked.map(function (t) { var v = {}; t.f.forEach(function (k) { v[k] = typeof t.o[k] === 'number' && isFinite(t.o[k]) ? t.o[k] : null; }); return v; }) }; }

    // ---- effects (their own random stream; none of this touches the simulation)
    var parts = [], floats = [], tweens = [], timers = [], shakeT = 0, shakeX = 0, shakeY = 0, hitstop = 0, flashes = [];
    g.burst = function (x, y, o) { o = o || {}; var n = o.n || 14, sp = o.speed || 220, life = o.life || 0.6, a0 = o.angle === undefined ? 0 : o.angle, spread = o.spread === undefined ? Math.PI * 2 : o.spread;
      for (var i = 0; i < n; i++) { var a = a0 + (g.fx() - 0.5) * spread, v = sp * (0.35 + g.fx() * 0.65);
        parts.push({ x: x, y: y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, g: o.gravity === undefined ? 600 : o.gravity, t: life * (0.6 + g.fx() * 0.4), life: life,
                     s: (o.size || 5) * (0.6 + g.fx() * 0.8), c: Array.isArray(o.color) ? o.color[Math.floor(g.fx() * o.color.length)] : (o.color || theme.accent), shape: o.shape || 'circle', glow: !!o.glow }); } };
    g.floatText = function (x, y, text, o) { o = o || {}; var said = String(text).replace(/^[+\-\u2212]\d+([.,]\d+)?/, '\u2066$&\u2069'), f = { x: x, y: y, text: said, t: o.life || 0.9, life: o.life || 0.9, c: o.color || theme.accent, size: o.size || 26 };
      // the same WORDS said again while they are still on the screen refresh that one (a button pressed five times wrote five on top of each other); a number is a count and every one of them shows
      if (!/\d/.test(said)) for (var i = 0; i < floats.length; i++) if (floats[i].text === said) { floats[i] = f; return; }
      floats.push(f); };
    g.shake = function (amount) { shakeT = Math.min(1, shakeT + (amount === undefined ? 0.4 : amount)); };
    g.hitstop = function (ms) { hitstop = Math.max(hitstop, (ms || 60) / 1000); };
    // g.impact(x, y, {power, color}): a hit the player SEES on a small screen. The frame holds on the moment of contact, the view moves in on it and back out, a shake and sparks. x, y: where the fist meets.
    var punch = null, PUNCH_LIFE = 0.26;
    g.impact = function (x, y, o) { if (typeof x !== 'number' || typeof y !== 'number' || !isFinite(x) || !isFinite(y)) fail('g.impact(x, y, {power, color}): x and y are where the hit lands, in world units');
      var p = clamp(o && o.power !== undefined ? +o.power || 0 : 1, 0.2, 2), col = (o && o.color) || ['#ffffff', '#fff3b0', theme.accent];
      punch = { x: x, y: y, t: PUNCH_LIFE, zoom: 0.16 * p }; g.hitstop(70 + 40 * p); g.shake(0.22 * p);
      g.burst(x, y, { n: Math.round(18 * p), color: col, speed: 320 * p, size: 11, life: 0.32, gravity: 200 }); };
    g.flash = function (color, alpha) { flashes.push({ c: color || '#fff', a: alpha === undefined ? 0.35 : alpha }); };
    g.tween = function (obj, to, dur, ease, done) { var from = {}; Object.keys(to).forEach(function (k) { from[k] = obj[k]; });
      tweens.push({ o: obj, from: from, to: to, t: 0, d: Math.max(0.001, dur || 0.3), e: EASE[ease || 'out'] || fail('ease: ' + Object.keys(EASE).join(', ')), done: done }); };
    g.after = function (sec, fn) { timers.push({ t: sec, fn: fn }); };
    // With phone play on, a camera that follows the player looks AHEAD of it: the player stands about a third from the side it came from, eased. Only for the player itself (the first thing the game
    // tracks): a camera on the middle of two fighters stays on their middle. y null: the camera keeps its height (a game that stands on a stage picture keeps g.cam.y at 0).
    var camLead = 0, camDir = 0, camLast = null;
    function lookAhead(x) {
      var p = tracked[0] && tracked[0].o; if (!p || typeof p.x !== 'number' || Math.abs(p.x - x) > 1) { camLead = 0; camLast = null; return 0; }
      if (camLast !== null && Math.abs(x - camLast) > 0.25) camDir = x > camLast ? 1 : -1;
      camLast = x; camLead = lerp(camLead, camDir * g.W / g.cam.zoom * 0.17, 0.05); return camLead; }
    g.camFollow = function (x, y, k) { k = k === undefined ? 0.12 : k; if (y === null || y === undefined) y = g.cam.y + g.H / 2 / g.cam.zoom; if (PHONE) { x += lookAhead(x); } g.cam.x = lerp(g.cam.x, x - g.W / 2 / g.cam.zoom, k); g.cam.y = lerp(g.cam.y, y - g.H / 2 / g.cam.zoom, k); };

    // ---- drawing helpers
    var gfx = g.gfx = {
      rrect: function (c, x, y, w, h, r) { r = Math.min(r, w / 2, h / 2); c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
        c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); },
      circle: function (c, x, y, r) { c.beginPath(); c.arc(x, y, r, 0, Math.PI * 2); },
      glow: function (c, x, y, r, color, alpha) { var gr = c.createRadialGradient(x, y, 0, x, y, r); gr.addColorStop(0, color); gr.addColorStop(1, 'rgba(0,0,0,0)');
        c.save(); c.globalAlpha = alpha === undefined ? 0.5 : alpha; c.globalCompositeOperation = 'lighter'; c.fillStyle = gr; c.fillRect(x - r, y - r, r * 2, r * 2); c.restore(); },
      vgrad: function (c, y0, y1, stops) { var gr = c.createLinearGradient(0, y0, 0, y1); stops.forEach(function (s, i) { gr.addColorStop(s[0], s[1]); }); return gr; },
      shadow: function (c, x, y, rx, ry, alpha) { c.save(); c.globalAlpha = alpha === undefined ? 0.3 : alpha; c.fillStyle = '#000'; c.beginPath(); c.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2); c.fill(); c.restore(); },
      text: function (c, str, x, y, o) { o = o || {}; c.save(); c.font = (o.weight || 700) + ' ' + (o.size || 24) + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif';
        c.direction = rtl ? 'rtl' : 'ltr'; c.textAlign = o.align || 'center'; c.textBaseline = o.base || 'middle';
        if (o.stroke !== false) { c.lineWidth = (o.size || 24) / 6; c.lineJoin = 'round'; c.strokeStyle = o.strokeColor || 'rgba(0,0,0,0.65)'; c.strokeText(str, x, y); }
        c.fillStyle = o.color || theme.text; c.fillText(str, x, y); c.restore(); } };

    // ---- view: the canvas fills the window, and the world is as tall or as wide as the window is
    // THE PLAY ROOM'S FLOOR: what is left between g.safe.top and g.safe.bottom is never under a fifth of the world's height (120 units). A long HUD in a small window asked for more than
    // the whole world (-291 units in the workspace's 390 px preview, review 2026-12-25) and a game that sized an array from the room died; past the floor the HUD lies over the play.
    // On a touch screen it never gets there: a header that would is one cut line (hudLayout). Without a finger a long header in a small window still can.
    var MIN_PLAY = 120;      // the least room a game is given
    var view = { s: 1, cw: 0, ch: 0, dpr: 1 }, padOn = false;
    var BASE = 600, onResize = null;
    // the bottom safe-area inset of the device (a notch phone's home bar), read from a hidden probe element: the joystick at rest stands above it (assemble.py .stick.rest)
    var safeProbe = document.createElement('div'); safeProbe.id = 'studio-safe-probe'; safeProbe.setAttribute('aria-hidden', 'true');
    safeProbe.style.cssText = 'position:fixed;left:0;bottom:0;width:0;height:0;visibility:hidden;pointer-events:none;padding-bottom:env(safe-area-inset-bottom,0px);padding-left:env(safe-area-inset-left,0px)'; document.body.appendChild(safeProbe);
    function insetBottom() { var cs = getComputedStyle(safeProbe); return parseFloat(view.rot ? cs.paddingLeft : cs.paddingBottom) || 0; }      // a turned page's bottom edge is the screen's left one
    // the screen pixels the on-screen controls really cover above the bottom of the world, MEASURED (their top edges), plus 8 spare: a layout of two rows (the d-pad's cross, two stacked buttons)
    // is taller than the fixed floors above, and whatever the game keeps above g.safe.bottom must not sit under a button. 0 when nothing is shown or nothing can be measured (the floors stand)
    function controlsCover(ch, worldPx) {
      var els = [].slice.call(document.querySelectorAll('#touch .tb')), top = Infinity;
      if (stickEl && stickEl.classList.contains('rest')) els.push(stickEl);
      els.forEach(function (e) { var r = e.getBoundingClientRect(); if (r.width > 0 && r.height > 0 && !e.closest('[hidden]')) top = Math.min(top, view.rot ? view.vw - r.right : r.top); });
      if (!isFinite(top)) return 0;
      return Math.max(0, (ch + worldPx) / 2 - top + 8);        // (ch + worldPx) / 2: where the world ends on the screen (it is centred)
    }
    // The world is laid out by the game when a play begins (init). A turned phone changes g.W x g.H, but a play already running keeps the world it began in (lock), drawn whole and centred
    // at the new scale, so every position the game stored stays on its ground and in proportion (the owner's game, 2026-12-21: after a turn the fighters floated, small, in a corner).
    // A game that wants the new shape defines relayout(g, prev): it is called once per change with prev = {W, H} of the old layout, and the world then takes the new size.
    var lock = null, pendingPrev = null;      // the world is always wide, so a screen can never be held the other way round than the play began
    // A page zoomed by a pinch (visualViewport.scale > 1) must not be laid out from its zoomed window: the layout is kept, and the zoom is undone (resetZoom).
    function zoomed() { var v = window.visualViewport; return !!v && v.scale > 1.01; }
    var viewMeta = document.querySelector('meta[name=viewport]'), VIEW_OK = 'width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover', resetAt = 0;
    var resetLater = null;
    function resetZoom() {
      if (!viewMeta) return; var now = Date.now();
      if (now - resetAt < 400) { if (resetLater === null) resetLater = setTimeout(function () { resetLater = null; if (zoomed()) resetZoom(); }, 400 - (now - resetAt)); return; }      // asked again too soon: once more when the pause ends, if the page is still zoomed
      resetAt = now;
      viewMeta.setAttribute('content', 'width=device-width,initial-scale=1,maximum-scale=1.01'); window.scrollTo(0, 0);
      setTimeout(function () { viewMeta.setAttribute('content', VIEW_OK); }, 60); }
    function fit() {
      if (zoomed() && view.cw) { resetZoom(); return; }
      // LANDSCAPE ONLY on a touch screen (the owner 2026-12-24): the world is always wide, and a screen held upright is drawn turned a quarter (the whole page body, so canvas,
      // buttons and screens turn together). Turning the phone then changes nothing in the world. The start screen is turned too: init() runs behind it and must see the layout the play will have
      // (unturned, the wide world was drawn at 30% and the fixed pixel bands left less than nothing between g.safe.top and g.safe.bottom: a game that sized an array by it died before the start).
      var vw = window.innerWidth, vh = window.innerHeight, rot = isTouchScreen() && vh > vw;
      var cw = rot ? vh : vw, ch = rot ? vw : vh, dpr = Math.min(window.devicePixelRatio || 1, 2), asp = rot ? vh / vw : (vw < vh ? 16 / 9 : vw / vh);      // never a tall world: a tall window that is not turned shows the whole 16:9 world, centred (no narrower: a narrower screen must not make it smaller still)
      turnBody(rot, vw, vh);
      var W, H;
      var small = PHONE && moves && isTouchScreen() && Math.min(cw, ch) < PHONE_MAX_SIDE;      // cw, ch: of the page, which is turned when the phone is upright
      if (small) { H = PHONE_BASE; W = clamp(Math.round(PHONE_BASE * asp), 560, 1500); }      // a phone held sideways: a nearer view, or a character is a thumbnail there
      else { H = BASE; W = clamp(Math.round(BASE * asp), 800, 1500); }
      if (lock && (lock.W !== W || lock.H !== H)) { if (def.relayout) { pendingPrev = lock; lock = { W: W, H: H }; } else { W = lock.W; H = lock.H; } }
      canvas.width = Math.round(cw * dpr); canvas.height = Math.round(ch * dpr); canvas.style.width = cw + 'px'; canvas.style.height = ch + 'px';
      view = { s: Math.min(cw / W, ch / H), cw: cw, ch: ch, dpr: dpr, vw: vw, vh: vh, rot: rot };
      g.W = W; g.H = H; g.scale = view.s;
      var bar = Math.max(0, (ch - H * view.s) / 2);      // the letterbox bar under the world: what of the controls' room lies there covers nothing
      g.safe = small ? cornerSafe(cw, ch) : { top: 0, bottom: Math.min(H - MIN_PLAY, Math.ceil(Math.max((padOn ? 124 : 0) - bar, (ctl.move === 'stick' && g.isTouch ? Math.max(18, insetBottom()) + 132 : 0) - bar, controlsCover(ch, H * view.s), 0) / view.s)), left: 0, right: 0 };        // 132 = the stick's 112 + its 12 gap + 8 spare, above the bottom margin max(18, safe-area inset)   // world units the on-screen controls cover: keep what matters above them
      if (onResize) onResize(g);
      if (pendingPrev) { var pv = pendingPrev; pendingPrev = null; if (g.status === 'playing' || g.status === 'paused') def.relayout(g, { W: pv.W, H: pv.H }); }
    }
    // On a phone held sideways the controls stand in the two lower corners, not in a band across the screen: the floor may run between them. left / right are the widths they take.
    function cornerSafe(cw, ch) {
      var s = view.s, ox = (cw - g.W * s) / 2, l = 0, r = 0, rest = stickEl && stickEl.classList.contains('rest') ? pageBox(stickEl) : null;
      if (rest && rest.right > rest.left) stickRight = rest.right;
      if (stickEl && g.isTouch) l = Math.max(0, stickRight + 8 - ox);
      [].slice.call(document.querySelectorAll('#touch .tb.act')).forEach(function (e) { var b = pageBox(e); if (b.right > b.left) r = Math.max(r, cw - ox - b.left + 8); });
      // pad: the height the controls really take in their corners, for a screen of cards that would lie under them
      return { top: 0, pad: Math.ceil(controlsCover(ch, g.H * s) / s), bottom: Math.ceil((Math.max(14, insetBottom() + 4)) / s), left: Math.ceil(l / s), right: Math.ceil(r / s) }; }
    var stickRight = 0;
    function pageBox(e) { var r = e.getBoundingClientRect(); return view.rot ? { left: r.top, right: r.bottom } : { left: r.left, right: r.right }; }      // where an element stands across the page: a turned page's x runs down the screen
    var ownGround;      // g.ground: the line the feet stand on in a side view, the top of the buttons (the bottom of the world where there are none). A game that sets its own keeps it.
    Object.defineProperty(g, 'ground', { configurable: true, get: function () { return ownGround !== undefined ? ownGround : g.H - g.safe.bottom; }, set: function (v) { ownGround = v; } });
    var vox = 0, voy = 0;
    function applyView() { vox = (view.cw - g.W * view.s) / 2; voy = (view.ch - g.H * view.s) / 2; }
    var turned = false;
    // the MAIN pointer is a finger: a laptop with a touch screen has touch support too, and nobody can turn its screen
    function isTouchScreen() { return !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches); }
    function turnBody(on, vw, vh) {
      if (on === false && !turned) return;
      turned = on; var st = document.body.style; document.body.classList.toggle('rot', on);
      st.position = on ? 'fixed' : ''; st.left = on ? vw + 'px' : ''; st.top = on ? '0' : ''; st.width = on ? vh + 'px' : ''; st.height = on ? vw + 'px' : '';
      st.transformOrigin = on ? '0 0' : ''; st.transform = on ? 'rotate(90deg)' : '';
    }
    // a touch is reported in the screen's pixels; a turned page needs it in its own: x runs down the screen, y from its right edge
    function toLocal(cx, cy) { return view.rot ? { x: cy, y: view.vw - cx } : { x: cx, y: cy }; }
    function toWorld(cx, cy) { var q = toLocal(cx, cy); return { x: (q.x - vox) / view.s / g.cam.zoom + g.cam.x, y: (q.y - voy) / view.s / g.cam.zoom + g.cam.y }; }
    g.onResize = function (fn) { onResize = fn; };

    // ---- keyboard, pointer, on-screen controls
    window.addEventListener('keydown', function (e) {
      if (e.code === 'KeyP' || e.code === 'Escape') { if (!e.repeat) togglePause(); e.preventDefault(); return; }
      var k = KEYS[e.code]; if (!k) return;
      if ((k === 'action3' || k === 'action4') && (e.ctrlKey || e.metaKey || e.altKey || !(ctl.buttons || []).some(function (b) { return b.name === k; }))) return;          // C, V, L and ; stay the browser's (copy, paste) unless the page has the button
      e.preventDefault(); g.sound.unlock();
      if (!held[k]) edge[k] = true; held[k] = true;
      if (g.status === 'title' && (k === 'action')) begin();
    });
    window.addEventListener('keyup', function (e) { var k = KEYS[e.code]; if (k) { var was = held[k]; held[k] = false; if (was || (k !== 'action3' && k !== 'action4')) e.preventDefault(); } });
    window.addEventListener('blur', function () { held = {}; });
    document.addEventListener('visibilitychange', function () { if (document.hidden && g.status === 'playing') togglePause(); });
    // What the page refuses so that fast taps and two thumbs never zoom it (the viewport meta and touch-action:none are not enough on iOS, which zooms by pinch and double tap whatever they say):
    // the iOS gesture events, a second finger moving, a double click, and a second touchend within 350 ms on the canvas or an on-screen control. Blocked: pinch, double-tap zoom.
    // Not blocked (no page can): the browser's own accessibility zoom of the system, which resetZoom undoes at once.
    ['gesturestart', 'gesturechange', 'gestureend'].forEach(function (n) { document.addEventListener(n, function (e) { e.preventDefault(); }, { passive: false }); });
    document.addEventListener('touchmove', function (e) { if (e.touches && e.touches.length > 1) e.preventDefault(); }, { passive: false });
    document.addEventListener('dblclick', function (e) { e.preventDefault(); }, { passive: false });
    // iOS zooms on a double tap and on a tap with a second finger before any touchend can stop it: the touch is refused at its start, on the playing surface and the game's own buttons ONLY.
    // Pointer events (what the kit reads) still come; the pause, sound and screen buttons keep their click.
    document.addEventListener('touchstart', function (e) { var t = e.target; if (e.cancelable && (t === canvas || (t.closest && t.closest('.tb')))) e.preventDefault(); }, { passive: false });
    document.addEventListener('touchend', function () { g.sound.unlock(); }, { capture: true, passive: true });          // a refused touchstart gives no click: the end of the touch starts the sound
    var lastTap = 0;
    document.addEventListener('touchend', function (e) { var t = e.target, now = Date.now(), ours = t === canvas || (t.closest && t.closest('.tb'));
      if (ours && now - lastTap < 350 && e.cancelable) e.preventDefault(); lastTap = now; }, { passive: false });
    if (window.visualViewport) { window.visualViewport.addEventListener('resize', function () { if (zoomed()) resetZoom(); }); window.visualViewport.addEventListener('scroll', function () { if (zoomed()) resetZoom(); }); }
    g.ofPlay = function (frac) { var P = g.play; return frac * (P && typeof P.h === 'number' && P.h > 0 ? P.h : g.H - g.safe.top - g.safe.bottom); };      // a character's height as a share of the playing area, not a fixed number
    var swipeStart = null;
    canvas.addEventListener('pointerdown', function (e) {
      g.sound.unlock(); g.isTouch = g.isTouch || e.pointerType === 'touch'; var p = toWorld(e.clientX, e.clientY);
      var ptr = input.pointer; ptr.x = p.x; ptr.y = p.y; ptr.down = true; ptr.justDown = true; ptr.id = e.pointerId; swipeStart = { x: p.x, y: p.y, t: g.time };
      var q = toLocal(e.clientX, e.clientY);
      if (ctl.move === 'stick' && g.isTouch && q.x < view.cw * 0.55) { stick.on = true; stick.ox = q.x; stick.oy = q.y; stick.x = 0; stick.y = 0; stick.id = e.pointerId; showStick(); }
      try { canvas.setPointerCapture(e.pointerId); } catch (x) { /* a synthetic pointer has none to capture */ }
    });
    canvas.addEventListener('pointermove', function (e) {
      var p = toWorld(e.clientX, e.clientY), ptr = input.pointer; ptr.dx += p.x - ptr.x; ptr.dy += p.y - ptr.y; ptr.x = p.x; ptr.y = p.y;
      if (stick.on && e.pointerId === stick.id) { var q = toLocal(e.clientX, e.clientY), dx = q.x - stick.ox, dy = q.y - stick.oy, r = 56, d, k; if (PHONE && stickAxis === 'x' && !ROSTER) dy = 0; d = Math.hypot(dx, dy) || 1; k = Math.min(1, d / r);
        stick.x = dx / d * k; stick.y = dy / d * k; moveKnob(); }
    });
    function pointerUp(e) {
      var ptr = input.pointer, p = toWorld(e.clientX, e.clientY); ptr.down = false; ptr.justUp = true; ptr.x = p.x; ptr.y = p.y;
      if (swipeStart) { var dx = p.x - swipeStart.x, dy = p.y - swipeStart.y; if (Math.hypot(dx, dy) > 40) input.swipe = { dx: dx, dy: dy, dir: Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : (dy > 0 ? 'down' : 'up') }; swipeStart = null; }
      if (stick.on && e.pointerId === stick.id) { stick.on = false; stick.x = stick.y = 0; hideStick(); }
    }
    canvas.addEventListener('pointerup', pointerUp); canvas.addEventListener('pointercancel', pointerUp);

    var pad = document.getElementById('touch'), stickEl = null, knobEl = null, btnEls = {};
    function showStick() { if (!stickEl) return; stickEl.classList.remove('rest'); stickEl.style.left = (stick.ox - 56) + 'px'; stickEl.style.top = (stick.oy - (PHONE && stickAxis === 'x' ? 36 : 56)) + 'px'; stickEl.hidden = false; moveKnob(); }
    function hideStick() { if (stickEl) { stickEl.classList.add('rest'); stickEl.style.left = ''; stickEl.style.top = ''; stickEl.hidden = false; moveKnob(); } }
    function moveKnob() { if (knobEl) knobEl.style.transform = 'translate(' + (stick.x * 40) + 'px,' + (stick.y * 40) + 'px)'; }
    function button(label, aria, name, cls) {
      var b = document.createElement('button'); b.type = 'button'; b.className = 'tb ' + (cls || ''); b.textContent = label; b.setAttribute('aria-label', aria || name); btnEls[name] = b;
      var on = function (e) { e.preventDefault(); g.sound.unlock(); if (!held[name]) edge[name] = true; held[name] = true; b.classList.add('on'); };
      var off = function (e) { e.preventDefault(); held[name] = false; b.classList.remove('on'); };
      b.addEventListener('pointerdown', on); b.addEventListener('pointerup', off); b.addEventListener('pointercancel', off); b.addEventListener('pointerleave', off);
      b.addEventListener('contextmenu', function (e) { e.preventDefault(); });
      return b; }
    var touchCapable = (navigator.maxTouchPoints || 0) > 0 || 'ontouchstart' in window || (window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    function buildPad() {
      if (!touchCapable) return; g.isTouch = true; var left = document.createElement('div'), right = document.createElement('div');
      left.className = 'padside'; right.className = 'padside right';
      var mv = ctl.move;
      if (mv === 'lr') { left.appendChild(button('◀', 'left', 'left', 'dir')); left.appendChild(button('▶', 'right', 'right', 'dir')); }
      else if (mv === 'dpad') { left.className += ' dpad';      // a cross of two rows (up above down, left and right beside it), not a row of four: a row of four 72 px buttons pushed an action button off a 390 px phone
        left.appendChild(button('◀', 'left', 'left', 'dir d-left')); left.appendChild(button('▲', 'up', 'up', 'dir d-up')); left.appendChild(button('▼', 'down', 'down', 'dir d-down')); left.appendChild(button('▶', 'right', 'right', 'dir d-right')); }
      else if (mv === 'stick') { stickEl = document.createElement('div'); stickEl.className = 'stick rest'; if (PHONE) stickEl.className += ' axis-' + stickAxis + WAYS.filter(function (w) { return ways.indexOf(w) < 0; }).map(function (w) { return ' no-' + w; }).join('');      // always visible at rest (bottom left), so the child sees where to put a thumb; it floats under the finger while held
         knobEl = document.createElement('div'); knobEl.className = 'knob'; stickEl.appendChild(knobEl); document.body.appendChild(stickEl); }
      (ctl.buttons || []).forEach(function (b) { if (ACTION_NAMES.indexOf(b.name) < 0) fail('a button is named action, action2, action3 or action4'); var el = button(b.label || '●', b.aria || b.name, b.name, 'act'); if (OWN) el.setAttribute('data-button', b.name); right.appendChild(el); });
      if (right.children.length > 2) { right.className += ' many'; pad.className = 'many';      // the first button under the thumb (bottom right), the second left of it, the third and fourth above them
        var SPOTS = ['2 / 2', '2 / 1', '1 / 2', '1 / 1']; [].slice.call(right.children).forEach(function (el, i) { if (i < 4) el.style.gridArea = SPOTS[i]; }); }
      if (left.children.length) pad.appendChild(left); if (right.children.length) pad.appendChild(right);
      if (PHONE) [].slice.call(right.children).forEach(function (b) {      // a word on a small round button is written small enough to stay inside it
        var size = 20; c2.save(); for (; size > 11; size--) { c2.font = '800 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif'; if (c2.measureText(b.textContent).width <= 48) break; } c2.restore();
        b.style.fontSize = size + 'px'; b.style.padding = '0'; b.style.overflowWrap = 'anywhere'; });
      pad.hidden = !(left.children.length || right.children.length); padOn = !pad.hidden; fit();
    }
    var screenEl = document.getElementById('screen'), sTitle = document.getElementById('screen-title'), sText = document.getElementById('screen-text'),
        sStats = document.getElementById('screen-stats'), sBtn = document.getElementById('screen-btn'), sProgress = document.getElementById('screen-progress'), muteBtn = document.getElementById('mute'), pauseBtn = document.getElementById('pausebtn');
    muteBtn.setAttribute('aria-label', L.mute); pauseBtn.setAttribute('aria-label', L.pause); muteBtn.innerHTML = ICONS.sound; pauseBtn.innerHTML = ICONS.pause;
    muteBtn.addEventListener('click', function () { g.sound.setMuted(!g.sound.muted()); muteBtn.innerHTML = g.sound.muted() ? ICONS.muted : ICONS.sound; muteBtn.setAttribute('aria-pressed', String(g.sound.muted())); });
    pauseBtn.addEventListener('click', function () { togglePause(); });
    function show(title, text, btn, stats) {
      sTitle.textContent = isolate(title); sText.textContent = isolate(text || ''); sBtn.textContent = btn; sStats.innerHTML = '';
      (stats || []).forEach(function (s) { var d = document.createElement('div'); d.className = 'stat'; var a = document.createElement('span'), b = document.createElement('b'); a.textContent = isolate(String(s[0])); b.textContent = isolate(String(s[1])); d.appendChild(a); d.appendChild(b); sStats.appendChild(d); });
      sProgress.hidden = true; screenEl.hidden = false; sBtn.focus && sBtn.focus({ preventScroll: true });
    }
    // The start screen: how to play (a keyboard hint only where there is no touch), and the player's saved progress when there is some (g.progress). Never in play.
    function startText() { return touchCapable ? withoutKeyHints(T.start) : T.start + (T.keys ? ' ' + T.keys : ''); }
    function showProgress() { var on = g.status === 'title' && !!progressText && S.stats().hits > 0; sProgress.textContent = on ? isolate(progressText) : ''; sProgress.hidden = !on; }
    sBtn.addEventListener('click', function () { g.sound.unlock(); if (g.status === 'paused') togglePause(); else begin(); });

    // ---- score, lives, end
    var extraStats = [], bestKey = 'studio-best-' + (def.title || '').slice(0, 40);
    try { g.best = parseInt(localStorage.getItem(bestKey) || '0', 10) || 0; } catch (e) { g.best = 0; }
    // ---- save: the game's progress on this device (save.js: one JSON entry per game, 64 KB, refused loudly when it cannot be kept, the kit is the only writer)
    var S = SAVE_KIT.create(function () { return localStorage; }, def.title);
    Object.defineProperties(g, { saveOk: { get: function () { return S.state.ok; }, enumerable: true },          // false when the browser keeps nothing (private mode): say so (g.saveNote)
                                 saveError: { get: function () { return S.state.error; }, enumerable: true } });
    g.saveNote = L.notsaved || ''; g.saveCap = S.cap; g.save = S.save; g.load = S.load;
    // g.progress('stage 3, 12 stars'): the player's saved progress in a short line. The kit shows it on the start screen only, and only when something saved was really loaded on this
    // device (a first visit shows nothing: no "stage 0"); a play never shows it (the owner's game drew "saved progress: stage 0 | stars: 5" under its title all through the play).
    var progressText = '';
    g.progress = function (text) { if (text !== null && text !== undefined && typeof text !== 'string') fail('g.progress(text): text is a short line of text'); progressText = (text || '').trim().slice(0, 120); };
    // g.goal(0..1, 'label'): how far the player is to the goal (the station, the finish, the boss). The kit draws it in the HUD, a bar WITH its label; a game draws no bar of its own.
    // g.meter('action2', 0..1): a charge, a cooldown, a turbo tank. On a phone it is a ring on that button; without touch it is a labelled bar in the HUD. A game draws no meter of its own.
    var goal = null, meters = {};
    g.goal = function (v, label) { if (typeof v !== 'number' || !isFinite(v)) fail('g.goal(value 0..1, label): value is a number'); if (typeof label !== 'string' || !label.trim()) fail('g.goal(value, label): the label says what the goal is');
      goal = { v: clamp(v, 0, 1), label: label.trim().slice(0, 24) }; };
    g.meter = function (name, v) { if (ACTION_NAMES.indexOf(name) < 0) fail('g.meter(name, 0..1): name is action, action2, action3 or action4'); if (typeof v !== 'number' || !isFinite(v)) fail('g.meter(name, value): value is a number 0..1');
      var b = (ctl.buttons || []).filter(function (x) { return x.name === name; })[0] || {};
      meters[name] = { v: clamp(v, 0, 1), label: String(b.aria || b.label || name).slice(0, 16) }; ring(name); };
    function clearMeters() {          // a new play starts with no meter: what the last play set is not shown until this one sets it again
      Object.keys(meters).forEach(function (k) { var el = btnEls[k], r = el && el.querySelector('svg.ring'); if (r) r.parentNode.removeChild(r); if (el) el.removeAttribute('data-meter'); });
      meters = {}; }
    function ring(name) {
      var el = btnEls[name], m = meters[name]; if (!el || !m) return;
      var svg = el.querySelector('svg.ring');
      if (!svg) { el.insertAdjacentHTML('beforeend', '<svg class="ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="track" cx="50" cy="50" r="46" pathLength="100"/><circle class="fill" cx="50" cy="50" r="46" pathLength="100"/></svg>');
        svg = el.querySelector('svg.ring'); }
      svg.lastChild.setAttribute('stroke-dasharray', (m.v * 100).toFixed(1) + ' 100'); el.setAttribute('data-meter', m.v.toFixed(2)); }
    g.addScore = function (n, x, y) { g.score += n; if (x !== undefined) g.floatText(x, y, '+' + n); };
    g.stat = function (label, value) { for (var i = 0; i < extraStats.length; i++) if (extraStats[i][0] === label) { extraStats[i][1] = String(value); return; } extraStats.push([label, String(value)]); };   // one line per label: set it as often as you like
    g.hurt = function () { if (g.lives > 0) { g.lives -= 1; g.shake(0.5); g.flash('#ff2d55', 0.25); g.sound.play('hurt'); if (g.lives <= 0) g.lose(); } };
    function finish(won) {
      if (g.status !== 'playing') return; g.status = won ? 'won' : 'lost'; g.sound.stopMusic(); g.sound.play(won ? 'win' : 'lose');
      var nb = g.score > g.best; if (nb) { g.best = g.score; try { localStorage.setItem(bestKey, String(g.best)); } catch (e) { /* private mode */ } }
      var stats = [[L.score, g.score], [L.best, g.best]].concat(extraStats); extraStats = [];
      if (def.onEnd) def.onEnd(g, won);
      setTimeout(function () { if (g.status === (won ? 'won' : 'lost')) show(won ? T.win : T.lose, nb ? L.newbest : '', L.again, stats); }, 450);
    }
    g.win = function () { finish(true); }; g.lose = function () { finish(false); };
    // An update can change the shape of what the last version saved. g.load completes and checks the shape; if init still throws on what it loaded, init runs again from the game's own defaults,
    // in memory only (the player's saved entry stays on the device until they really play and save), and the error is kept for the probe. A second throw is the game's own and goes on as before.
    var toTheFight = false;      // the probe: a play of a fighting game begins with its first fight, not on the choosing screen
    function runInit() {
      var before = S.stats().hits;
      try { def.init(g); return; } catch (e) { if (S.stats().hits === before) throw e; S.recover(true, e && e.message); }
      try { g.state = {}; def.init(g); } finally { S.recover(false); }
    }
    function begin() {
      camLead = 0; camDir = 0; camLast = null; punch = null; heroPx = 0; pushed = {};
      lock = null; fit(); applyView(); lock = { W: g.W, H: g.H };      // a new play lays out for the screen as it is now, and keeps that world until it ends
      S.replay();        // a replay starts from the same saved state every time
      g.rand = rng(g.seed); g.fx = rng(g.seed ^ 0x9e3779b9); g.status = 'playing'; g.score = 0; g.lives = def.lives === undefined ? 0 : def.lives; g.time = 0; g.steps = 0; motionTrack = {}; walkTrack = {}; callIdx = {};
      parts = []; floats = []; tweens = []; timers = []; flashes = []; shakeT = 0; hitstop = 0; g.cam.x = g.cam.y = 0; g.cam.zoom = 1; g.state = {};
      nearTrack = null; depthLast = null; depthMost = 0; depthSeen = false;
      tracked = []; motionsAsked = []; struck = null; fightAt = -1; g.play = null; goal = null; clearMeters(); hudLines = Object.create(null); hudOrder = []; textRects = {}; textRectsN = 0; figures = { count: 0, maxPx: 0 }; hudBars = Object.create(null); barOrder = [];
      Object.keys(held).forEach(function (k) { held[k] = false; }); edge = {}; extraStats = [];
      var P0 = input.pointer; P0.x = P0.y = P0.dx = P0.dy = 0; P0.down = P0.justDown = P0.justUp = false; input.swipe = null; stick.on = false; stick.x = stick.y = 0; swipeStart = null;     // a play starts from no touch at all
      screenEl.hidden = true; sProgress.hidden = true; runInit(); if (toTheFight && rosterNow) rosterNow.skip(); g.sound.play('click'); if (def.music) g.sound.music(def.music);
    }
    function togglePause() {
      if (g.status === 'playing') { g.status = 'paused'; show(L.paused, '', L.resume); }
      else if (g.status === 'paused') { g.status = 'playing'; if (PHONE) fit(); screenEl.hidden = true; }
    }

    // ---- the step and the frame
    // The stick stands where a game may have declared arrow buttons: a push over the threshold is a press (input.pressed('left')), as a tap on an arrow is; a push held is one press, and it ends only
    // well under the threshold (a thumb trembles). Read during a hit's pause too, as a key is.
    var pushed = {}, LET_GO = 0.12;
    function stickPress() {
      WAYS.forEach(function (w) { var v = w === 'left' ? -stick.x : w === 'right' ? stick.x : w === 'up' ? -stick.y : stick.y, on = stick.on && v > (w === 'left' || w === 'right' ? 0.35 : 0.5) - (pushed[w] ? LET_GO : 0);
        if (on && !pushed[w] && !held[w]) edge[w] = true; pushed[w] = on; }); }
    function readInput() {
      var kx = (held.right ? 1 : 0) - (held.left ? 1 : 0), ky = (held.down ? 1 : 0) - (held.up ? 1 : 0);
      input.left = !!held.left || stick.x < -0.35; input.right = !!held.right || stick.x > 0.35; input.up = !!held.up || stick.y < -0.35; input.down = !!held.down || stick.y > 0.35;
      if (PHONE) { stickPress(); WAYS.forEach(function (w) { input[w] = !!held[w] || pushed[w]; }); }      // a thumb that pushes sideways drifts up and down: it does not jump or duck by that
      input.x = clamp(kx + (stick.on ? stick.x : 0), -1, 1); input.y = clamp(ky + (stick.on ? stick.y : 0), -1, 1);
      input.action = !!held.action; input.action2 = !!held.action2; input.action3 = !!held.action3; input.action4 = !!held.action4;
    }
    function step() {
      if (g.status !== 'playing') return;
      if (hitstop > 0) { hitstop -= STEP; if (PHONE) stickPress(); return; }
      readInput(); g.steps += 1; g.time += STEP;
      if (def.timeLimit && g.time >= def.timeLimit) { def.update(g, STEP, input); return g.lose(); }
      def.update(g, STEP, input);
      if (ROSTER && g.steps === 30 && !(rosterNow && rosterNow.used)) fail('a fighting game opens on the choosing screen: g.state.roster = g.roster([...], {onFight}) in init, and "if (g.state.roster.update(dt, input)) return;" first in update');
      // effects advance with the step so a replay at any speed looks the same
      for (var i = tweens.length - 1; i >= 0; i--) { var tw = tweens[i]; tw.t += STEP; var k = Math.min(1, tw.t / tw.d), e = tw.e(k);
        Object.keys(tw.to).forEach(function (key) { tw.o[key] = lerp(tw.from[key], tw.to[key], e); }); if (k >= 1) { tweens.splice(i, 1); if (tw.done) tw.done(); } }
      for (i = timers.length - 1; i >= 0; i--) { timers[i].t -= STEP; if (timers[i].t <= 0) { var f = timers[i].fn; timers.splice(i, 1); f(g); } }
      for (i = parts.length - 1; i >= 0; i--) { var p = parts[i]; p.vy += p.g * STEP; p.x += p.vx * STEP; p.y += p.vy * STEP; p.t -= STEP; if (p.t <= 0) parts.splice(i, 1); }
      for (i = floats.length - 1; i >= 0; i--) { floats[i].t -= STEP; floats[i].y -= 40 * STEP; if (floats[i].t <= 0) floats.splice(i, 1); }
      if (punch && (punch.t -= STEP) <= 0) punch = null;
      shakeT = Math.max(0, shakeT - STEP * 1.8); flashes = flashes.map(function (f) { return { c: f.c, a: f.a - STEP * 1.6 }; }).filter(function (f) { return f.a > 0; });
      input.pointer.justDown = false; input.pointer.justUp = false; input.pointer.dx = 0; input.pointer.dy = 0; input.swipe = null; edge = {};
    }
    // ---- the HUD: its own top layer. It is drawn after everything the game draws (draw, the effects, drawUI), on a dark rounded backdrop, so a sprite that flies through the top of
    // the screen passes UNDER it and the words stay readable on any background (the owner's game: a star behind "best 50", an asteroid under the pause button). The band it takes,
    // with the pause and sound buttons, is g.safe.top: a game keeps what matters below it, as it keeps it above g.safe.bottom.
    // g.hud.line(key, text): a line of the game's own (the stage, the half, the timer of a match, a hint) that the kit writes INSIDE its HUD, wrapped with the score: a line wider than the room the pause and
    // sound buttons leave is wrapped at its spaces (or cut with an ellipsis), so it never runs under them or off the screen. text '' or null removes the line. At most 4 lines of 40 characters, kept in the order they
    // were first set; a play starts with none. Each line is its own bidirectional isolate, so an English line on a Hebrew page keeps its own punctuation.
    var hudLines = Object.create(null), hudOrder = [];
    g.hud = { line: function (key, text) {
      if (typeof key !== 'string' || !/^[A-Za-z0-9_.-]{1,24}$/.test(key)) fail('g.hud.line(key, text): key is 1-24 letters, digits, _ . -');
      if (text === null || text === undefined || text === '') { if (key in hudLines) { delete hudLines[key]; hudOrder.splice(hudOrder.indexOf(key), 1); } return; }
      if (!(typeof text === 'string' || (typeof text === 'number' && isFinite(text)))) fail('g.hud.line(key, text): text is a string or a finite number');
      text = String(text); if (text.length > 40) fail('g.hud.line(key, text): text is at most 40 characters');
      if (!(key in hudLines)) { if (hudOrder.length >= 4) fail('g.hud.line: at most 4 lines at once; remove one first (g.hud.line(key, ""))'); hudOrder.push(key); }
      hudLines[key] = text; } };
    // g.hud.bar(key, {label, value 0..1, color}): the health or energy bar of a player, in a frame Google drew (ART.ui, game_parts.py). At most two: the first at the top left, the second at the top right, both
    // under the score. The kit draws only what changes: the fill, what a blow has just taken (it stays pale for a moment, then goes) and the name. A game that carries no frame shows "Dan 80%" as words in the
    // HUD: never a bar drawn by code.
    var UI = ART.ui || null, uiImgs = {}, hudBars = Object.create(null), barOrder = [];
    if (UI) Object.keys(UI).forEach(function (n) { var im = new Image(); im.src = UI[n].path; uiImgs[n] = im; });
    function barAt(b, t) { return b.value + (b.from - b.value) * clamp(1 - (t - b.at - 0.25) / 0.4, 0, 1); }          // the pale part at time t
    g.hud.bar = function (key, o) {
      if (!(typeof key === 'string' && /^[A-Za-z0-9_.-]{1,24}$/.test(key))) fail('g.hud.bar(key, options): key is 1-24 letters, digits, _ . -');
      if (o === null) { if (key in hudBars) { delete hudBars[key]; barOrder.splice(barOrder.indexOf(key), 1); } return; }
      if (!o || typeof o !== 'object') fail('g.hud.bar(key, {label, value, color}): the options are an object, or null to take the bar away');
      Object.keys(o).forEach(function (k) { if (['label', 'value', 'color'].indexOf(k) < 0) fail('g.hud.bar(key, options): ' + k + ' is not one of label, value, color'); });
      if (typeof o.label !== 'string' || !o.label.trim() || o.label.length > 16) fail('g.hud.bar(key, options): label is a name of 1 to 16 characters');
      if (typeof o.value !== 'number' || !isFinite(o.value)) fail('g.hud.bar(key, options): value is a number 0..1');
      if (o.color !== undefined && !/^#[0-9a-fA-F]{6}$/.test(o.color)) fail('g.hud.bar(key, options): color is #rrggbb');
      var was = hudBars[key], v = clamp(o.value, 0, 1);
      if (!was) { if (barOrder.length >= 2) fail('g.hud.bar: at most 2 bars at once; take one away first (g.hud.bar(key, null))'); barOrder.push(key); }
      hudBars[key] = { label: o.label.trim(), color: o.color || theme.accent, value: v, from: was ? (v < was.value ? barAt(was, g.time) : v === was.value ? was.from : v) : v, at: was && v === was.value ? was.at : g.time }; };
    // A frame stretched to any size: its corners keep their shape, its sides are stretched (nine pieces without the middle, which is its hole). (x, y, w, h) is the hole, `edge` how thick the rim is. Made once for
    // each size, on whole pixels, so that no line shows between the pieces.
    var frameMade = {};
    function rimOf(d) { return [d.window[0], d.window[1], d.w - d.window[0] - d.window[2], d.h - d.window[1] - d.window[3]]; }          // left, top, right, bottom, in the picture's pixels
    function frameScale(d, w, h, edge) { return Math.min(edge / Math.max.apply(null, rimOf(d)), w / 2 / Math.max(1, d.r), h / 2 / Math.max(1, d.r)); }
    function drawFrame(c, name, x, y, w, h, edge) {
      var d = UI[name], im = uiImgs[name]; if (!ready(im)) return false;
      var rim = rimOf(d), l = rim[0], t = rim[1], r = rim[2], b = rim[3], k = frameScale(d, w, h, edge), s = view.s * view.dpr;
      function px(v) { return Math.max(1, Math.round(v * k * s)); }
      var L = px(l + d.r), R = px(r + d.r), T = px(t + d.r), B = px(b + d.r), W = Math.max(L + R + 1, Math.round((w + (l + r) * k) * s)), H = Math.max(T + B + 1, Math.round((h + (t + b) * k) * s)), key = [W, H, L, T].join('x');
      var made = frameMade[name + key];
      if (!made) {
        made = document.createElement('canvas'); made.width = W; made.height = H; var m = made.getContext('2d'); m.imageSmoothingQuality = 'high';
        var sx = [0, l + d.r, d.w - r - d.r], sw = [l + d.r, d.w - l - r - 2 * d.r, r + d.r], sy = [0, t + d.r, d.h - b - d.r], sh = [t + d.r, d.h - t - b - 2 * d.r, b + d.r], dx = [0, L, W - R], dw = [L, W - L - R, R], dy = [0, T, H - B], dh = [T, H - T - B, B];
        for (var i = 0; i < 3; i++) for (var j = 0; j < 3; j++) if ((i !== 1 || j !== 1)) m.drawImage(im, sx[i], sy[j], Math.max(1, sw[i]), Math.max(1, sh[j]), dx[i], dy[j], dw[i], dh[j]);
        if (Object.keys(frameMade).length > 24) frameMade = {}; frameMade[name + key] = made; }
      c.drawImage(made, x - l * k, y - t * k, w + (l + r) * k, h + (t + b) * k); return true; }
    var hudBox = null, hudCache = { key: null, lay: null }, CHIPS_PX = 136;      // the sound and pause buttons, from the screen's edge: max(10 px, inset) + 48 + 10 + 48, and a 20 px gap
    function hudParts() { var out = [L.score + ' ' + g.score];
      if (def.lives !== undefined) out.push('♥'.repeat(Math.max(0, g.lives)));
      if (def.timeLimit) out.push(L.time + ' ' + Math.max(0, Math.ceil(def.timeLimit - g.time)));
      if (g.best) out.push(L.best + ' ' + g.best);
      hudOrder.forEach(function (k) { out.push('\u2068' + hudLines[k] + '\u2069'); });
      if (!UI) barOrder.forEach(function (k) { out.push('\u2068' + hudBars[k].label + ' ' + Math.ceil(hudBars[k].value * 100) + '%\u2069'); });
      return out; }
    function hudExtras() { var r = [];
      if (goal) r.push(goal);
      if (!padOn) Object.keys(meters).forEach(function (k) { r.push(meters[k]); });
      return r; }
    // The HUD's lines in the width the sound and pause buttons leave (a long line wraps, it never runs under them), then a row of labelled bars (g.goal, and g.meter without touch).
    function hudLayout() {
      var size = Math.max(22, 17 / view.s), pad = size * (UI ? 0.95 : 0.7), parts = hudParts(), extras = hudExtras(), bar = size * 4.5, sep = '   ·   ';
      var key = [view.s, g.W, topInset, kitBottom, barOrder.length, parts.join('|'), extras.map(function (r) { return r.label; }).join('|')].join('#');
      if (hudCache.key === key) return hudCache.lay;
      var avail = Math.max(size * 6, g.W - CHIPS_PX / view.s - pad * 2), lines = [], cur = '', xrows = [], row = [], rw = 0;
      c2.save(); c2.font = '700 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif'; c2.direction = rtl ? 'rtl' : 'ltr';
      function fitLines(p) {      // a part wider than the room: wrapped at its spaces, a word wider than the room is cut with an ellipsis; each piece keeps the part's own isolate
        var iso = p.charAt(0) === '\u2068', raw = iso ? p.slice(1, -1) : p, words = raw.split(' '), out = [], line = '', w;
        function wrap(t) { return iso ? '\u2068' + t + '\u2069' : t; }
        function fits(t) { return c2.measureText(isolate(wrap(t))).width <= avail; }
        words.forEach(function (word) {
          var t = line ? line + ' ' + word : word;
          if (fits(t)) { line = t; return; }
          if (line) { out.push(wrap(line)); line = ''; }
          if (fits(word)) { line = word; return; }
          w = word; while (w.length > 1 && !fits(w + '\u2026')) w = w.slice(0, -1); line = w + '\u2026'; });
        if (line) out.push(wrap(line)); return out; }
      parts.forEach(function (p) {
        if (c2.measureText(isolate(p)).width > avail) { var pieces = fitLines(p); if (cur) lines.push(cur); for (var q = 0; q < pieces.length - 1; q++) lines.push(pieces[q]); cur = pieces[pieces.length - 1]; return; }
        var t = cur ? cur + sep + p : p; if (cur && c2.measureText(isolate(t)).width > avail) { lines.push(cur); cur = p; } else cur = t; });
      lines.push(cur); lines = lines.map(function (l) { return { t: isolate(l), w: c2.measureText(isolate(l)).width }; });
      c2.font = '700 ' + size * 0.8 + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif';
      extras.forEach(function (r) { var w = c2.measureText(r.label).width + size * 0.4 + bar;
        if (row.length && rw + size * 0.9 + w > avail) { xrows.push({ items: row, w: rw }); row = []; rw = 0; }
        row.push({ r: r, lw: w - size * 0.4 - bar }); rw += (row.length > 1 ? size * 0.9 : 0) + w; });
      if (row.length) xrows.push({ items: row, w: rw });
      // A HEADER NEVER TAKES THE PLAY of a phone: where all of it would leave less than the floor (a small turned phone, four long lines), it is one line, the score, lives and time first and the
      // rest cut with an ellipsis, and the bars are thin ones without words.
      var thin = [];
      var under = UI ? (barOrder.length ? 2.42 : 0.52) : 0.3;          // under the words: the frame's rim and, below it, the row of the two bars
      if (isTouchScreen() && size * (1.2 + 1.4 * (lines.length + xrows.length - 1) + 0.85 + under) > g.H - kitBottom - MIN_PLAY) {
        c2.font = '700 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif';
        var one = '';
        if (def.lives !== undefined && def.timeLimit) parts.splice(1, 2, parts[2], parts[1]);      // the time before the hearts: many lives never push it off the line
        for (var k = 0; k < parts.length; k++) {
          var p = parts[k], head = one ? one + sep : '';
          if (c2.measureText(isolate(head + p)).width <= avail) { one = head + p; continue; }
          var iso = p.charAt(0) === '\u2068', raw = iso ? p.slice(1, -1) : p, cut = function () { return head + (iso ? '\u2068' + raw + '\u2026\u2069' : raw + '\u2026'); };
          while (raw.length > 1 && c2.measureText(isolate(cut())).width > avail) raw = raw.slice(0, -1);
          one = cut(); break; }
        lines = [{ t: isolate(one), w: c2.measureText(isolate(one)).width }]; xrows = []; thin = extras;
      }
      if (isTouchScreen() && lines.length + xrows.length > 2) {          // a phone: two lines at most. What was on the further ones joins the second, cut; the labelled bars become thin ones
        if (lines.length > 2) { c2.font = '700 ' + size + 'px system-ui, -apple-system, "Segoe UI", Arial, sans-serif';
          var rest = lines.slice(1).map(function (l) { return l.t.replace(/[\u2066-\u2069]/g, ''); }).join(sep);
          if (c2.measureText(isolate(rest)).width > avail) { while (rest.length > 1 && c2.measureText(isolate(rest + '\u2026')).width > avail) rest = rest.slice(0, -1); rest += '\u2026'; }
          lines = [lines[0], { t: isolate(rest), w: c2.measureText(isolate(rest)).width }]; }
        xrows = []; thin = extras; }
      c2.restore();
      var n = lines.length + xrows.length, width = Math.max.apply(null, lines.map(function (l) { return l.w; }).concat(xrows.map(function (x) { return x.w; })));
      hudCache = { key: key, lay: { size: size, pad: pad, lines: lines, xrows: xrows, thin: thin, bar: bar, width: width, rows: n, bottom: size * (1.2 + 1.4 * (n - 1) + 0.85 + (thin.length ? 0.35 : 0)) } };
      return hudCache.lay; }
    var topProbe = document.createElement('div'); topProbe.setAttribute('aria-hidden', 'true');
    topProbe.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;visibility:hidden;pointer-events:none;padding-top:env(safe-area-inset-top,0px);padding-right:env(safe-area-inset-right,0px)'; document.body.appendChild(topProbe);
    var topInset = 0;
    function readTopInset() { var cs = getComputedStyle(topProbe); topInset = parseFloat(view.rot ? cs.paddingRight : cs.paddingTop) || 0; }      // a turned page's top edge is the screen's right one
    readTopInset();
    function hudRim(hl) { return UI ? hl.size * 0.22 : 0; }          // the rim of the frame of the score
    function hudOwn() { var hl = hudLayout(); return hl.bottom + hudRim(hl) + hl.size * 0.3; }          // the score and the room under it, without the buttons
    // only what of the buttons lies over the world: in a letterboxed window they sit in the bar above it (the pause and sound buttons: 48 px under max(10 px, the top inset, read once a frame))
    function hudChips() { return Math.max(10, topInset) + 48 + 8 - Math.max(0, ((view.ch || 0) - BASE * view.s) / 2); }
    function hudBand() { return Math.max(hudOwn(), hudChips() / (view.s || 1)); }
    // the two bars: under the score and the buttons, on the two sides of the screen. Their place is kept from the first frame, also while the picture of the frame is loading.
    function barRow(band) { var size = hudLayout().size, rim = size * 0.3, y = (band === undefined ? (hudAbove() ? hudOwn() : hudBand()) : band) + rim, w = Math.min(g.W * 0.4, g.W / 2 - size * 1.2), h = size * 1.05;
      return { y: y, w: w, h: h, rim: rim, x: [size * 0.35 + rim, g.W - size * 0.35 - rim - w], bottom: y + h + rim + size * 0.25 }; }
    // A window of another shape leaves an empty bar above the world (the workspace's phone preview, a split screen). Where the whole HUD (score, frame and bars) fits there, below the
    // screen's own inset, it is drawn there and takes nothing from the game; on the world it took up to all of a small one (12 px left for play, measured 2026-12-25).
    function hudTall() { var hl = hudLayout(); return UI && barOrder.length ? barRow(hudOwn()).bottom : hl.bottom + hudRim(hl); }
    function hudAbove() { return (view.ch - g.H * view.s) / 2 >= hudTall() * view.s + topInset; }
    function hudTop() { return Math.min(Math.max(0, g.H - kitBottom - MIN_PLAY), Math.ceil(hudAbove() ? Math.max(0, hudChips() / (view.s || 1)) : UI && barOrder.length ? barRow().bottom : hudBand())); }
    var barsDrawn = [];
    function drawBars(c) {
      barsDrawn = []; if (!UI || !barOrder.length) return; var q = barRow();
      barOrder.forEach(function (key, i) { var b = hudBars[key], x = q.x[i], pale = Math.max(b.value, barAt(b, g.time)), low = b.value <= 0.25;
        function part(v, color) { if (v <= 0) return; c.fillStyle = color; c.fillRect(i ? x + q.w * (1 - v) : x, q.y, q.w * v, q.h); }
        var framed = ready(uiImgs.bar);
        if (framed) {
          c.save(); gfx.rrect(c, x, q.y, q.w, q.h, UI.bar.r * frameScale(UI.bar, q.w, q.h, q.rim)); c.clip(); part(1, 'rgba(6,10,22,0.8)'); part(pale, '#ffe9b0'); part(b.value, low ? '#ff3b3b' : b.color); c.restore(); drawFrame(c, 'bar', x, q.y, q.w, q.h, q.rim); }
        var said = framed ? b.label : b.label + ' ' + Math.ceil(b.value * 100) + '%'; c.save(); c.font = '700 100px system-ui, -apple-system, "Segoe UI", Arial, sans-serif'; var long = c.measureText(said).width / 100; c.restore();          // a long name is written smaller, never outside its bar
        gfx.text(c, said, i ? x + q.w - q.h * 0.5 : x + q.h * 0.5, q.y + q.h / 2, { size: Math.min(q.h * 0.72, (q.w - q.h) / long), align: i ? 'right' : 'left', color: '#ffffff', stroke: true });
        barsDrawn.push({ key: key, label: b.label, value: b.value, pale: pale, framed: framed, x: vox + x * view.s, y: voy + (q.y - (hudAbove() ? hudTall() : 0)) * view.s, w: q.w * view.s, h: q.h * view.s }); }); }
    // g.safe is the game's to read, and a game can write it. The kit keeps its own copy of the two bands (kitBands), written only while the kit itself lays the screen out (fit),
    // and that copy is what the probe measures: a game that sets g.safe.bottom = g.H, or assigns a new g.safe, changes its own view and not the measure.
    var safeRaw = { top: 0, bottom: 0, left: 0, right: 0 }, kitBottom = 0, kitFitting = false;
    Object.defineProperty(g, 'safe', { enumerable: true, get: function () { safeRaw.top = hudTop(); return safeRaw; },
      set: function (v) { safeRaw = v || { top: 0, bottom: 0, left: 0, right: 0 }; if (kitFitting) { kitBottom = +safeRaw.bottom || 0; kitFitting = false; } } });     // one-shot: only the layout's own first assignment; g.onResize, called inside fit after it, is the game's
    fit = (function (layout) { return function () { kitFitting = true; try { layout(); } finally { kitFitting = false; } }; })(fit);
    function kitBands() { return { top: hudTop(), bottom: kitBottom }; }
    function drawHUD(c) {
      var hl = hudLayout(), size = hl.size, pad8 = hl.pad, x0 = rtl ? g.W - pad8 : pad8, dir = rtl ? -1 : 1, bar = hl.bar;
      var bw = hl.width + pad8 * 1.4, bx = rtl ? x0 + pad8 * 0.7 - bw : x0 - pad8 * 0.7, by = size * 0.3, bh = hl.bottom - by;
      if (UI && ready(uiImgs.panel)) {          // under the words, in the shape of the hole of the frame Google drew
        c.save(); c.fillStyle = 'rgba(6,10,22,0.72)'; gfx.rrect(c, bx, by, bw, bh, UI.panel.r * frameScale(UI.panel, bw, bh, hudRim(hl))); c.fill(); c.restore();
      } else {
      c.save(); c.fillStyle = 'rgba(6,10,22,0.72)'; gfx.rrect(c, bx, by, bw, bh, size * 0.55); c.fill();
      c.lineWidth = Math.max(1, 1 / view.s); c.strokeStyle = 'rgba(255,255,255,0.14)'; c.stroke(); c.restore(); }
      hudBox = { x: vox + bx * view.s, y: voy + (by - (hudAbove() ? hudTall() : 0)) * view.s, w: bw * view.s, h: bh * view.s, rows: hl.rows, pad: pad8 * 0.7 * view.s };
      if (UI) drawFrame(c, 'panel', bx, by, bw, bh, hudRim(hl)); drawBars(c);
      hl.lines.forEach(function (l, i) { gfx.text(c, l.t, x0, size * (1.2 + 1.4 * i), { size: size, align: rtl ? 'right' : 'left', color: theme.text }); });
      hl.thin.forEach(function (r, i) { var w = (hl.width - size * 0.4 * (hl.thin.length - 1)) / hl.thin.length, l = (rtl ? x0 - hl.width : x0) + i * (w + size * 0.4), t = size * 1.9;
        c.save(); c.fillStyle = 'rgba(255,255,255,0.18)'; c.fillRect(l, t, w, size * 0.18); c.fillStyle = theme.accent; c.fillRect(rtl ? l + w * (1 - r.v) : l, t, w * r.v, size * 0.18); c.restore(); });
      hl.xrows.forEach(function (xr, j) {
        var y = size * (1.2 + 1.4 * (hl.lines.length + j)), x = x0;
        xr.items.forEach(function (it) { var r = it.r;
          gfx.text(c, r.label, x, y, { size: size * 0.8, align: rtl ? 'right' : 'left', color: theme.text });
          x += dir * (it.lw + size * 0.4); var bl = rtl ? x - bar : x, bt = y - size * 0.24;
          c.save(); c.fillStyle = 'rgba(255,255,255,0.18)'; gfx.rrect(c, bl, bt, bar, size * 0.48, size * 0.24); c.fill();
          if (r.v > 0) { c.fillStyle = theme.accent; gfx.rrect(c, rtl ? bl + bar * (1 - r.v) : bl, bt, Math.max(size * 0.48, bar * r.v), size * 0.48, size * 0.24); c.fill(); }
          c.restore(); x += dir * (bar + size * 0.9); }); });
    }
    var drawHUDRaw = drawHUD; drawHUD = function (c) { kitText += 1; try { drawHUDRaw(c); } finally { kitText -= 1; } };      // the kit's own HUD words are not the game's: they are not measured as the game's text
    var screenM = null;      // the screen's own transform of this frame, before the camera (the view and the shake)
    g.toScreen = function (c) { if (c === c2 && screenM) c.setTransform(screenM); };
    function render() {
      codeDrawing = false; callIdx = {}; warmBodies(); rosterSweep();
      depthNow = null; depthLow = 0; depthPath = null;
      if (clipsWaiting && document.body) { clipsWaiting = false; Object.keys(motionImgs).forEach(function (r) { Object.keys(motionImgs[r]).forEach(function (m) { if (motionImgs[r][m].d.clip) clipMake(motionImgs[r][m].d); }); }); }
      drawnArcs = []; drawnTexts = []; readTopInset();
      var c = c2; c.setTransform(1, 0, 0, 1, 0, 0); c.fillStyle = theme.bg; c.fillRect(0, 0, canvas.width, canvas.height);
      applyView(); c.setTransform(view.s * view.dpr, 0, 0, view.s * view.dpr, vox * view.dpr, voy * view.dpr);
      c.save(); c.beginPath(); c.rect(0, 0, g.W, g.H); c.clip();
      if (shakeT > 0) { var m = shakeT * shakeT * 22; shakeX = Math.sin(g.steps * 12.9898) * m; shakeY = Math.cos(g.steps * 78.233) * m; c.translate(shakeX, shakeY); }   // a function of the step: a render never consumes the effects' random stream
      var apart = PHONE || !!punch; if (apart) c.save();      // read before the game draws: a hit it declares while drawing starts with the next frame
      if (punch) { var pz = 1 + punch.zoom * punch.t / PUNCH_LIFE, px = (punch.x - g.cam.x) * g.cam.zoom, py = (punch.y - g.cam.y) * g.cam.zoom; c.translate(px, py); c.scale(pz, pz); c.translate(-px, -py); }      // the world only: the HUD stays where it is
      screenM = c.getTransform(); c.save(); c.scale(g.cam.zoom, g.cam.zoom); c.translate(-g.cam.x, -g.cam.y);
      codeDrawing = true;
      maskStart();
      if (g.status !== 'title') def.draw(g, c); else if (def.draw) { try { def.draw(g, c); } catch (e) { /* a title screen before init draws nothing */ } }
      codeDrawing = false;
      maskEnd();
      if (depthOn) depthNear();
      parts.forEach(function (p) { c.globalAlpha = clamp(p.t / p.life, 0, 1); c.fillStyle = p.c;
        if (p.glow) gfx.glow(c, p.x, p.y, p.s * 4, p.c, c.globalAlpha * 0.6);
        if (p.shape === 'square') c.fillRect(p.x - p.s / 2, p.y - p.s / 2, p.s, p.s); else { c.beginPath(); c.arc(p.x, p.y, p.s / 2, 0, 7); c.fill(); } });
      c.globalAlpha = 1; kitText += 1; floats.forEach(function (f) { c.globalAlpha = clamp(f.t / f.life * 1.6, 0, 1); gfx.text(c, f.text, f.x, f.y, { size: f.size, color: f.c }); }); kitText -= 1; c.globalAlpha = 1;
      c.restore(); if (apart) c.restore(); screenM = c.getTransform();
      flashes.forEach(function (f) { c.globalAlpha = f.a; c.fillStyle = f.c; c.fillRect(0, 0, g.W, g.H); }); c.globalAlpha = 1;
      if (def.drawUI) def.drawUI(g, c);
      var above = g.status !== 'title' && hudAbove();
      if (g.status !== 'title' && !above) drawHUD(c);
      c.restore();
      if (above) { c.save(); c.translate(0, -hudTall()); drawHUD(c); c.restore(); }       // outside the world's clip: the bar above it
      drawnNow = findDrawnControls();
    }
    var last = performance.now(), acc = 0, frozen = false;
    // An error in a step or a picture goes on to window.onerror (the probe's page_error) and does not end the game: the canvas is cleaned and the loop goes on, twice a second after ten in a row.
    var broken = 0;
    function frame(now) {
      var whole = false;
      try { oneFrame(now); whole = true; broken = 0; } finally {
        if (!whole) { broken += 1; passive = false; codeDrawing = false; kitText = 0; canvas.width = canvas.width; }
        if (broken < 10) requestAnimationFrame(frame); else setTimeout(function () { requestAnimationFrame(frame); }, 500); } }
    function oneFrame(now) {
      if (view.rot) { if (window.innerWidth !== view.vw || window.innerHeight !== view.vh) { fit(); applyView(); } } else if (window.innerWidth !== view.cw || window.innerHeight !== view.ch) { fit(); applyView(); }       // a phone that turned and did not say so (no resize event yet, or a stale size)
      acc += Math.min(0.1, (now - last) / 1000); last = now; var n = 0;
      if (frozen) acc = 0;          // the probe replays plays step by step: the real clock must not step the game between two of its calls
      while (acc >= STEP && n < 6) { step(); acc -= STEP; n += 1; } if (n === 6) acc = 0;
      g.frames += 1; passive = frozen; try { render(); } finally { passive = false; } clipSweep();
    }

    // ---- what the probe may read and drive (read-only state, a deterministic stepper)
    var script = null;
    window.__studio = Object.freeze({
      worldCode: function () { return { big_rects: worldCode.bigRects, largest_share: worldCode.largest }; },
      status: function () { return g.status; },
      stats: function () { return { status: g.status, score: g.score, lives: g.lives, time: g.time, steps: g.steps, frames: g.frames, best: g.best, scale: g.scale, W: g.W, H: g.H,
                                    touch: g.isTouch, photos: { declared: g.photos.length, loaded: g.photos.filter(function (p) { return p.complete && p.naturalWidth; }).length, draws: photoDraws },
                                    safe: g.safe, counters: Object.keys(counterTexts), counters_overflow: counterOverflow, save: S.stats(),
                                    art: { hero: { declared: !!heroImg, loaded: ready(heroImg), draws: heroDraws }, stages: { declared: stageImgs.length, loaded: stageImgs.filter(ready).length, draws: stageDraws }, sprites: spriteStats() }, controls: { move: ctl.move, buttons: (ctl.buttons || []).length, buttonNames: (ctl.buttons || []).map(function (b) { return b.name; }), pointer: ctl.pointer }, sound: g.sound.info(), hudPx: Math.max(22, 17 / view.s) * view.s,
                                    depth: depthOn ? { declared: layers.filter(Boolean).length, loaded: layers.filter(function (l) { return l && depthReady(l); }).length, last: depthLast, most: depthMost, seen: depthSeen } : null,
                                    hud: { bars: barsDrawn, frame: UI ? { declared: Object.keys(UI).length, loaded: Object.keys(UI).filter(function (n) { return ready(uiImgs[n]); }).length } : null, box: hudBox, top: g.safe.top, lines: hudOrder.map(function (k) { return hudLines[k]; }), rendered: hudCache.lay ? hudCache.lay.lines.map(function (l) { return l.t; }) : [] }, textRects: Object.keys(textRects).map(function (k) { return textRects[k]; }), figures: { count: figures.count, maxPx: figures.maxPx }, bands: kitBands(), phone: PHONE ? { moves: moves, axis: stickAxis, ways: ways, heroPx: heroPx, camX: g.cam.x, zoom: punch ? 1 + punch.zoom * punch.t / PUNCH_LIFE : 1, safe: { left: g.safe.left, right: g.safe.right } } : null, progress: { text: progressText, shown: !sProgress.hidden }, goal: goal, meters: meters, keyHints: !touchCapable, struck: struck, fight: fightAt >= 0 && g.time - fightAt <= 0.1 }; },
      start: function () { begin(); return g.status; },            // always a fresh play from the seed: what a replay needs
      // run n steps with scripted input: script = [[step, 'left', true], ...]; returns the status. Draws once at the end (and every `every` steps when it is given: the probe's look at an animation).
      run: function (n, sc, every) { sc = (sc || []).slice().sort(function (a, b) { return a[0] - b[0]; }); var i = 0, at = 0;
        for (var s = 0; s < n && g.status === 'playing'; s++, at++) { while (i < sc.length && sc[i][0] <= at) { var e = sc[i++]; if (e[1] === 'pointer') { var P = input.pointer; P.x = e[2]; P.y = e[3]; P.down = !!e[4]; P.justDown = !!e[4]; P.justUp = !e[4]; }
              else { if (e[2] && !held[e[1]]) edge[e[1]] = true; held[e[1]] = !!e[2]; } } step(); if (every && (s + 1) % every === 0) render(); }
        Object.keys(held).forEach(function (k) { held[k] = false; }); render(); return g.status; },
      // the picture, and the saved progress the start screen shows (g.progress): a game that shows what it loaded only there still shows it
      hash: function () { var d = c2.getImageData(0, 0, canvas.width, canvas.height).data, h = 0x811c9dc5; for (var i = 0; i < d.length; i += 97) { h ^= d[i]; h = Math.imul(h, 0x01000193); }
        for (i = 0; i < progressText.length; i++) { h ^= progressText.charCodeAt(i); h = Math.imul(h, 0x01000193); } return h >>> 0; },
      toTheFight: function (on) { toTheFight = !!on; return !!rosterNow; },
      freeze: function (on) { if (on && !frozen) rosterFreeze(); frozen = !!on; },
      // a fighting game: the screen it is on, the fighters whose strips are held now and the memory their pixels take (width x height x 4)
      roster: function () { if (!ROSTER) return null; var bytes = 0, strips = 0; rosterHeld().forEach(function (r) { Object.keys(motionImgs[r]).forEach(function (m) { var im = motionImgs[r][m].im; if (im) { strips += 1; bytes += im.naturalWidth * im.naturalHeight * 4; } }); });
        return { fighters: ART.roster.length, held: rosterHeld(), strips: strips, bytes: bytes, arenas: Object.keys(liveVids).length, screen: rosterNow ? rosterNow.state() : null }; },
      // each motion's own video: how many there are, how many are ready, playing, refused by this device
      clips: function () { var all = Object.keys(clips).map(function (k) { return clips[k]; }); return { total: all.length, ready: all.filter(function (c) { return c.v.readyState >= 2; }).length, playing: all.filter(function (c) { return !c.v.paused; }).map(function (c) { return { src: c.v.getAttribute('src'), at: c.v.currentTime }; }), failed: clipsFailed }; },
      // what the game declared (g.play, g.track) and what it draws that looks like a control, read now
      declared: function () { return declaredNow(); },
      drawnControls: function () { return drawnNow.slice(); },
      // n steps with whatever is held NOW (a real finger on the page keeps its button down): no script, nothing released at the end; draws once
      advance: function (n) { for (var s = 0; s < n && g.status === 'playing'; s++) step(); render(); return g.status; },
      // the same, and the declared fields read every `every` steps: [{s: the step count, v: the tracked fields}]; a jump that is over by the last step is still seen
      sample: function (n, every) { var out = []; for (var s = 0; s < n && g.status === 'playing'; s++) { step(); if ((s + 1) % every === 0) { render(); out.push({ s: g.steps, v: declaredNow().tracked, h: window.__studio.hash() }); } } render(); return out; },
      // persist(false): plays the probe replays start from the saved state of that moment and write nothing to the device; persist(true): back to the device's own entry
      persist: function (on) { S.persist(on); },
      // one write through the same g.save the game uses, and the read of it after a reload: the proof that this browser keeps what the kit saves
      saveProof: function (op) { return S.proof(op); },
      // the saved state as text, and a start on a given saved state (nothing reaches the device): the probe compares a start on what was loaded with a start on a blank device
      savedText: function () { return S.text(); },
      useSaved: function (text) { S.useSaved(text); },
      world: function () { return { W: g.W, H: g.H, vox: vox, voy: voy, s: view.s, rot: !!view.rot }; },
      motionsAsked: function () { return OWN ? motionsAsked.slice() : null; } });

    window.addEventListener('resize', function () { fit(); applyView(); });
    window.addEventListener('orientationchange', function () { [0, 150, 500].forEach(function (ms) { setTimeout(function () { fit(); applyView(); }, ms); }); });
    if (window.visualViewport) window.visualViewport.addEventListener('resize', function () { fit(); applyView(); });
    fit(); applyView(); buildPad();
    document.title = def.title; show(def.title, startText(), L.start);
    try { runInit(); } catch (e) { fail('init failed before the start screen: ' + e.message); }
    showProgress();
    requestAnimationFrame(frame);
    return g;
  }

  window.Studio = { game: game, counter: function (n, total) { return '\u2066' + n + ' / ' + total + '\u2069'; }, ease: EASE, clamp: clamp, lerp: lerp, version: 2, art: window.StudioArt, physics: window.StudioPhysics,
                    tiles: window.StudioPhysics.tiles, moveBody: window.StudioPhysics.moveBody, platformer: window.StudioPhysics.platformer, stepBody: window.StudioPhysics.stepBody,
                    actor: window.StudioPhysics.actor, foes: window.StudioPhysics.foes,
                    ball: window.StudioPhysics.ball, overlap: window.StudioPhysics.overlap };
})();
