/* 148AI Studio: the save of a game's progress on the device (2026-12-16).
 *
 * The kit is the only writer: ONE JSON entry per game in localStorage, named from the game's title ('studio-save-' + the first 40 letters, the way the best score's
 * key is named), holding { key: JSON text }. A game never sees localStorage (the guard refuses the word); it calls g.save(key, value) and g.load(key, fallback).
 *   - a key is 1-40 letters, digits, _ . -; a value is JSON; the WHOLE entry is at most 64 KB (65536 characters): a call that would break any of these is REFUSED
 *     (returns false, error says why, and the probe fails the build); it is never cut and never half written;
 *   - ok is false when the browser keeps nothing (private mode, a sandboxed frame): the game still works for this visit, from memory, and says so;
 *   - no network, no other game's entry: the name is the only thing this code reads or writes.
 * The probe replays plays from a snapshot (persist(false)) so a replay never reaches the device and starts from the same saved state every time.
 * The browser kit (studio.js) and the tests (node, with a fake storage) run this same file.
 */
(function (root) {
  'use strict';
  var CAP = 65536, KEY_RE = /^[A-Za-z0-9_.-]{1,40}$/;

  function create(getStorage, title) {
    var name = 'studio-save-' + String(title || '').slice(0, 40), saved = {}, live = true, snap = '{}', st = { ok: true, error: '' },
        n = { saves: 0, loads: 0, hits: 0, rejected: 0, firstError: '' };
    function read() {
      try {
        var raw = getStorage().getItem(name), o = raw ? JSON.parse(raw) : {}, out = {};
        if (!o || typeof o !== 'object' || Array.isArray(o)) return {};
        Object.keys(o).forEach(function (k) { if (KEY_RE.test(k) && typeof o[k] === 'string') out[k] = o[k]; });
        return out;
      } catch (e) { st.ok = false; return {}; }
    }
    saved = read();
    function refuse(why) { st.error = why; n.rejected += 1; if (!n.firstError) n.firstError = why; return false; }
    function save(key, value) {
      n.saves += 1;
      if (typeof key !== 'string' || !KEY_RE.test(key)) return refuse('g.save: the key must be 1-40 letters, digits, _ . or -');
      var text; try { text = JSON.stringify(value); } catch (e) { return refuse('g.save: the value must be JSON (' + e.message + ')'); }
      if (typeof text !== 'string') return refuse('g.save: the value must be JSON (not undefined or a function)');
      var next = {}; Object.keys(saved).forEach(function (k) { next[k] = saved[k]; }); next[key] = text;
      var whole = JSON.stringify(next);
      if (whole.length > CAP) return refuse('g.save: the whole save would be ' + whole.length + ' characters; at most ' + CAP + ' (64 KB): keep the progress compact (numbers and short lists, not copies of the world)');
      saved = next; st.error = '';
      if (!live) return true;           // a replay of the probe: it never reaches the device
      try { getStorage().setItem(name, whole); st.ok = true; return true; } catch (e) { st.ok = false; return false; }
    }
    function load(key, fallback) {
      n.loads += 1;
      if (typeof key !== 'string' || !KEY_RE.test(key) || !Object.prototype.hasOwnProperty.call(saved, key)) return fallback;
      try { var v = JSON.parse(saved[key]); n.hits += 1; return v; } catch (e) { return fallback; }
    }
    return {
      state: st, cap: CAP, name: name, save: save, load: load,
      persist: function (on) { if (!on && live) snap = JSON.stringify(saved); if (on && !live) saved = JSON.parse(snap); live = !!on; },
      replay: function () { if (!live) saved = JSON.parse(snap); },               // a play of a replay starts from the saved state of that moment
      stats: function () { return { ok: st.ok, error: n.firstError, cap: CAP, saves: n.saves, loads: n.loads, hits: n.hits, rejected: n.rejected, keys: Object.keys(saved), bytes: JSON.stringify(saved).length }; },
      proof: function (op) { var want = { n: 7, s: '\u05e9\u05dc\u05d5\u05dd \u2713', l: [1, 2, 3] };
        if (op === 'write') return { ok: save('__probe', want), error: st.error, want: want };
        return { value: load('__probe', null), want: want }; }
    };
  }
  root.StudioSave = { create: create, CAP: CAP };
})(typeof window !== 'undefined' ? window : this);
