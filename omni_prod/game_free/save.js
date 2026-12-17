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
    var name = 'studio-save-' + String(title || '').slice(0, 40), saved = {}, live = true, snap = '{}', shadow = false, raw0 = null, bakName = 'studio-backup-' + String(title || '').slice(0, 40), bakLen = 0, bakSkipped = false, st = { ok: true, error: '' },
        n = { saves: 0, loads: 0, hits: 0, rejected: 0, firstError: '', writeFailed: 0, mismatched: 0, recovered: 0, initError: '' };
    function read() {
      var raw;
      try { raw = getStorage().getItem(name); } catch (e) { st.ok = false; return {}; }
      raw0 = raw;                                                  // the entry exactly as the device held it when the page opened (for the one backup of a restart)
      try { var bak = getStorage().getItem(bakName); bakLen = bak ? bak.length : 0; } catch (e) { bakLen = 0; }          // the browser keeps nothing here (private mode, a sandboxed frame)
      try {
        var o = raw ? JSON.parse(raw) : {}, out = {};
        if (!o || typeof o !== 'object' || Array.isArray(o)) return {};
        Object.keys(o).forEach(function (k) { if (KEY_RE.test(k) && k !== '__proto__' && typeof o[k] === 'string') out[k] = o[k]; });
        return out;
      } catch (e) { return {}; }                                // a damaged entry is ignored; the storage itself works, so saveOk stays true
    }
    saved = read();
    function refuse(why) { st.error = why; n.rejected += 1; if (!n.firstError) n.firstError = why; return false; }
    function save(key, value) {
      n.saves += 1;
      if (typeof key !== 'string' || !KEY_RE.test(key) || key === '__proto__') return refuse('g.save: the key must be 1-40 letters, digits, _ . or - (and not __proto__)');
      var text; try { text = JSON.stringify(value); } catch (e) { return refuse('g.save: the value must be JSON (' + e.message + ')'); }
      if (typeof text !== 'string') return refuse('g.save: the value must be JSON (not undefined or a function)');
      var next = {}; Object.keys(saved).forEach(function (k) { next[k] = saved[k]; }); next[key] = text;
      var whole = JSON.stringify(next);
      if (whole.length > CAP) return refuse('g.save: the whole save would be ' + whole.length + ' characters; at most ' + CAP + ' (64 KB): keep the progress compact (numbers and short lists, not copies of the world)');
      saved = next; st.error = '';
      if (!live) return true;                     // a replay of the probe: it never reaches the device
      if (shadow) return false;                   // a game starting again from its defaults: the value is held in memory, it is NOT on the device
      try { getStorage().setItem(name, whole); st.ok = true; return true; } catch (e) { st.ok = false; n.writeFailed += 1; st.error = 'g.save: the browser refused the write (private mode or storage full): the progress is kept for this visit only'; return false; }       // the browser refused the write (private mode, storage full): not the game's fault
    }
    // A game is updated and its saved shape changes. What comes back is the saved value completed from the fallback (a plain object gets the keys it lacks, at every depth), and a saved value
    // of another kind than the fallback (a number where the fallback is a list) is not used: the fallback is. A fallback of undefined or null declares no shape: the saved value as it is.
    function plain(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }
    function copy(v) { if (v === undefined) return v; try { return JSON.parse(JSON.stringify(v)); } catch (e) { return v; } }
    function unsafe(k) { return k === '__proto__' || k === 'constructor' || k === 'prototype'; }
    function reconcile(v, fb) {
      if (fb === undefined || fb === null) return { v: v, ok: true };
      if (plain(fb)) {
        if (!plain(v)) return { v: copy(fb), ok: false };
        var out = {}, ok = true; Object.keys(v).forEach(function (k) { if (!unsafe(k)) out[k] = v[k]; });
        Object.keys(fb).forEach(function (k) {
          if (unsafe(k)) return;
          if (!Object.prototype.hasOwnProperty.call(v, k)) { out[k] = copy(fb[k]); return; }          // a key the old save lacks: the fallback's
          var r = reconcile(v[k], fb[k]); out[k] = r.v; if (!r.ok) ok = false; });
        return { v: out, ok: ok };
      }
      if (Array.isArray(fb)) {
        if (!Array.isArray(v)) return { v: copy(fb), ok: false };
        if (fb.length && plain(fb[0])) {          // a list of rows (a table, a squad): each saved row is completed from the first row of the fallback
          var okAll = true, rows = v.map(function (row) { var r = reconcile(row, fb[0]); if (!r.ok) okAll = false; return plain(row) ? r.v : row; });          // a row that is not an object is kept as saved (counted as a mismatch), never swapped for a template row
          return { v: rows, ok: okAll };
        }
        return { v: v, ok: true };                // an empty fallback list, or a list of plain values: as saved
      }
      return typeof v === typeof fb ? { v: v, ok: true } : { v: copy(fb), ok: false };
    }
    function load(key, fallback) {
      n.loads += 1;
      if (shadow || typeof key !== 'string' || !KEY_RE.test(key) || !Object.prototype.hasOwnProperty.call(saved, key)) return copy(fallback);          // always a copy: a write into the result never changes the game's own fallback
      var v; try { v = JSON.parse(saved[key]); } catch (e) { return copy(fallback); }
      var r = reconcile(v, fallback);
      if (r.ok) { n.hits += 1; return r.v; }
      n.mismatched += 1; return r.v;
    }
    return {
      state: st, cap: CAP, name: name, save: save, load: load,
      persist: function (on) { if (!on && live) snap = JSON.stringify(saved); if (on && !live) saved = JSON.parse(snap); live = !!on; },
      replay: function () { if (!live) saved = JSON.parse(snap); },
      // the probe shows the game a given saved state (live = false: nothing reaches the device); the device's own entry as text, to compare a start on it with a start on a blank device
      useSaved: function (text) { snap = text; saved = JSON.parse(text); live = false; },
      text: function () { return JSON.stringify(saved); },
      // a game whose init threw on what it loaded starts again from its own defaults, IN MEMORY: while `on`, g.load answers the fallback and g.save never reaches the device; the player's entry stays
      // as it is until they really play and save. The error is kept so the probe can tell the game's author (it may be a bug that has nothing to do with saving).
      // The FIRST restart also keeps one copy of the entry as the device held it, under its own key ('studio-backup-<title>': a prefix no game entry can have, since those start with 'studio-save-'):
      // a bug that only shows on the data of an older version must not cost the player a season at their first save. It is never overwritten and the game's g.load and g.save never see it. It does NOT
      // count in the game's 64 KB (a game that saves 40 KB keeps saving 40 KB); its own size is bounded instead: an entry over 64 KB gets no copy (backup_skipped in the stats). The kit has no screen to
      // offer it back: it is there for a later fixed version or a person to restore.
      recover: function (on, message) {
        if (on) {
          n.recovered += 1; if (!n.initError) n.initError = String(message || '').slice(0, 200);
          if (live && raw0 && !bakLen) {
            if (raw0.length > CAP) bakSkipped = true;
            else { try { getStorage().setItem(bakName, raw0); bakLen = raw0.length; } catch (e) { /* no room or no storage: the restart goes on without a copy */ } }
          }
        }
        shadow = !!on;
      },
      stats: function () { return { ok: st.ok, error: n.firstError, cap: CAP, saves: n.saves, loads: n.loads, hits: n.hits, rejected: n.rejected, write_failed: n.writeFailed, mismatched: n.mismatched, recovered: n.recovered, init_error: n.initError, backup: bakLen > 0, backup_skipped: bakSkipped, keys: Object.keys(saved), bytes: JSON.stringify(saved).length }; },
      proof: function (op) { var want = { n: 7, s: '\u05e9\u05dc\u05d5\u05dd \u2713', l: [1, 2, 3] };
        if (op === 'write') return { ok: save('__probe', want), error: st.error, want: want };
        return { value: load('__probe', null), want: want }; }
    };
  }
  root.StudioSave = { create: create, CAP: CAP };
})(typeof window !== 'undefined' ? window : this);
