"""Visual quality engineering (Production Assurance v2 §6; issue #6 P1 "Visual QA").

For each viewport (desktop 1440x900, mobile 390x844 with touch) the product is
started inside the browser sandbox (no network, headless Chromium, the same
start contract as the preview), "/" is opened in its initial (empty) state and
a DOM audit runs. Findings are measured, never inferred from pixels alone:

  no_mobile_viewport mobile: no meta viewport, the phone shows the page zoomed out
  h_overflow        the page scrolls sideways (wider than the viewport)
  offscreen_control a button/link/field lies outside the viewport horizontally
  overlap           two visible controls cover each other
  header_covered    content painted over a sticky or fixed top bar while the page scrolls, or text read through a
                    see-through one
  float_overlap     a fixed/sticky element (a floating WhatsApp or call button, a header) covers a control or a line of text
                    that cannot be scrolled clear of it, is larger than FLOAT_LIMITS['max_float_px'], or the page keeps no
                    bottom padding for it; measured while the page is scrolled, on "/" and the pages its own links reach
                    (ADVISORY: see FLOAT_PROMOTION below)
  clipped_text      text cut by its box (overflow hidden, content wider)
  small_touch       mobile: a control smaller than 24x24 CSS px (WCAG 2.2 AA 2.5.8)
  broken_image      an <img> that failed to load
  unnamed_control   a button/link with no accessible name
  unlabelled_field  a form field with no label / aria-label / title
  low_contrast      text below WCAG AA contrast (4.5:1, 3:1 for large text)
  tiny_text         mobile: text under 12px
  missing_lang      <html> has no lang
  rtl_mismatch      mostly-Hebrew page not rendered right-to-left
  positive_tabindex tabindex > 0 (breaks keyboard order)
  console_error     console error or uncaught exception on load

Since bld_cb2d1b90a90f430c98603d14f8afa1a8 (2026-11-24): no_mobile_viewport reads the meta tag itself -- a page that
overflows is zoomed out WITH one, and "no meta viewport" sent six repairs to the wrong place -- and h_overflow names the
element that sticks out furthest (tag, class, x range, size; not one inside a clipping box or a fixed one) and, on a
phone with a meta viewport, measures the page against the phone's own width.

Screenshots (JPEG) are returned for evidence and stored by the caller; they
are never sent to any third party. Only rules proven free of false positives on
stored working products block (DEFAULT_ENFORCED; OMNI_VISUAL_QA_ENFORCE
overrides, '' = shadow); the rest are recorded as advisories.
"""
from __future__ import annotations

import base64
import json
import logging
import os

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .browser_probe import BROWSER_PROFILE
from .sandbox_script import staged_script

log = logging.getLogger(__name__)

VISUAL_FAILURE_ID = 'VISUAL'
VIEWPORTS = {'desktop': {'width': 1440, 'height': 900, 'mobile': False},
             'mobile': {'width': 390, 'height': 844, 'mobile': True}}
RULES = ('no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'header_covered', 'float_overlap', 'clipped_text', 'small_touch', 'broken_image', 'unnamed_control',
         'unlabelled_field', 'low_contrast', 'tiny_text', 'missing_lang', 'rtl_mismatch', 'positive_tabindex',
         'console_error')


# float_overlap (the owner's brief build bld_85c75f5d, 2026-12-13): the model's CSS made a floating WhatsApp button
# (position:fixed) cover the "reserve a table" button and a line of text on every page. Nothing enforced the prompt's
# "never covers text"; `overlap` only compares controls, on "/", in the first state, without scrolling.
# Every bound of the scan is here, in one place; the script reads this table (json), and a value that is not a positive
# number raises when the module loads, never a silent default.
FLOAT_LIMITS = {
    'max_pages': 4,            # "/" and three more pages reached by the site's own links; the rest is counted (more_pages)
    'max_steps': 60,           # scroll positions of one page; a page that needs more says so (limits_hit 'steps')
    'step_fraction': 0.8,      # a scroll step is this share of the viewport height
    'max_floats': 8,           # fixed/sticky elements measured on one page
    'max_text': 8000,          # text nodes read on one page
    'max_controls': 120,       # controls read on one page
    'max_elements': 20000,     # elements walked to find the floats (a float last in a very large page is still found)
    'budget_s': 30,            # all pages together, after the home page; a page not reached is named (skipped)
    'hard_wall_s': 45,         # the whole scan: a page that never answers ends the scan here (PARTIAL/NOT_RUN), not the run
    'page_timeout_ms': 8000,   # one page.goto
    'clear_gap_px': 8,         # a target is clear of a float only with this much room between it and the screen's edge
    'max_float_px': 64,        # a floating button is at most this wide and this tall (fixed, not a bar, at most button_text_max chars)
    'button_text_max': 40,
}
# Floats this rule never judges: the platform's own "Built with 148AI" badge (omni_prod/branding.py _inject_html_badge,
# fixed bottom-right, injected into every product); it is not the model's CSS, and the owner's build must not be told to move it.
FLOAT_EXEMPT = ('a[data-148ai-brand]',)
FLOAT_PROMOTION = ('float_overlap is ADVISORY (not in DEFAULT_ENFORCED). It moves there, in its own PR, only after a '
                   'verify-replay over the stored working products (gate_replay --verify, float_overlap in its summary) '
                   'shows flagged: 0 AND incomplete: 0 (0 findings on every version that worked, and every version scanned '
                   'completely: a version that did not scan proves nothing, and a version whose visual check did not run at all (an ERROR, '
                   'a NOT_RUN, a chain that failed before the visual stage) counts as incomplete), with the run id as evidence.')


def float_limits(limits: dict | None = None) -> dict:
    """FLOAT_LIMITS (or `limits`, which may only override its keys), checked: every value a positive number. Raises
    ValueError, never defaults."""
    table = dict(FLOAT_LIMITS)
    for k in (limits or {}):
        if k not in FLOAT_LIMITS:
            raise ValueError(f'unknown float limit {k!r}')
    table.update(limits or {})
    for k, v in table.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise ValueError(f'FLOAT_LIMITS[{k!r}] must be a positive number, not {v!r}')
    return table


float_limits()

# Runs inside the sandbox; argv[1] = viewport name. Free of omni_prod imports.
SCRIPT = r'''
import base64, json, os, subprocess, sys, time, urllib.request
VIEW = {"desktop": (1440, 900, False), "mobile": (390, 844, True)}[sys.argv[1]]
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%d" % port
for _ in range(60):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); break
    except Exception:
        time.sleep(0.5)
AUDIT = r"""(mobile) => {
  const F = [];
  const add = (kind, el, detail) => F.push({kind, detail: (detail || '').slice(0, 160),
      at: el ? (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/)[0] : '')) : ''});
  const vw = window.innerWidth, vh = window.innerHeight;
  const vis = (el) => { const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0; };
  const doc = document.documentElement;
  const meta = document.querySelector('meta[name="viewport" i]');
  const metaOk = !!(meta && /width|initial-scale/i.test(meta.getAttribute('content') || ''));
  if (mobile && !metaOk) add('no_mobile_viewport', meta, (meta ? 'meta viewport "' + (meta.getAttribute('content') || '') + '" sets no width' : 'no meta viewport in the page') + ': the phone shows it zoomed out (layout width ' + vw + 'px on a ' + screen.width + 'px phone)');
  const limit = (mobile && metaOk) ? Math.min(vw, screen.width) : vw;
  if (doc.scrollWidth > limit + 2) {
    const sx = window.scrollX;
    const clipped = (el) => { for (let a = el; a && a !== document.body && a !== doc; a = a.parentElement) { const s = getComputedStyle(a);
      if (s.position === 'fixed') return true; if (a !== el && ['hidden', 'clip', 'auto', 'scroll'].includes(s.overflowX)) return true; } return false; };
    let worst = null, out = 0, box = null;
    const all = document.querySelectorAll('body *');
    for (let i = 0; i < all.length && i < 4000; i++) {
      const r = all[i].getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      const left = r.left + sx, right = r.right + sx, beyond = Math.max(right - limit, -left);
      if (beyond > out + 0.5 && !clipped(all[i])) { worst = all[i]; out = beyond; box = [left, right, r.width, r.height].map(Math.round); }
    }
    add('h_overflow', worst, 'page width ' + doc.scrollWidth + 'px > viewport ' + limit + 'px' + (box ? '; it sticks out at x ' + box[0] + '..' + box[1] + ' (' + box[2] + 'x' + box[3] + ')' : ''));
  }
  if (!doc.getAttribute('lang')) add('missing_lang', doc, '');
  const text = document.body ? document.body.innerText : '';
  const heb = (text.match(/[֐-׿]/g) || []).length, lat = (text.match(/[A-Za-z]/g) || []).length;
  if (heb > 20 && heb > lat && getComputedStyle(document.body).direction !== 'rtl') add('rtl_mismatch', document.body, 'Hebrew text rendered ' + getComputedStyle(document.body).direction);
  const controls = [...document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, [role=button]')].filter(vis);
  for (const el of controls) {
    const r = el.getBoundingClientRect();
    if (r.right > vw + 2 || r.left < -2) add('offscreen_control', el, 'x ' + Math.round(r.left) + '..' + Math.round(r.right));
    if (mobile && (r.width < 24 || r.height < 24) && !(el.tagName === 'A' && getComputedStyle(el).display === 'inline'))
      add('small_touch', el, Math.round(r.width) + 'x' + Math.round(r.height));
    const name = (el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('aria-labelledby') || '').trim();
    if ((el.tagName === 'BUTTON' || el.tagName === 'A' || el.getAttribute('role') === 'button') && !name && !(el.innerText || '').trim()
        && !el.querySelector('img[alt]:not([alt=""]), svg title')) add('unnamed_control', el, '');
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) && !['submit', 'button', 'reset', 'image'].includes(el.type)) {
      const labelled = name || el.closest('label') || (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]'));
      if (!labelled) add('unlabelled_field', el, el.getAttribute('placeholder') ? 'placeholder only' : '');
    }
    if (parseInt(el.getAttribute('tabindex') || '0', 10) > 0) add('positive_tabindex', el, el.getAttribute('tabindex'));
  }
  const boxes = controls.slice(0, 80).map(el => [el, el.getBoundingClientRect()]);
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const [a, ra] = boxes[i], [b, rb] = boxes[j];
    if (a.contains(b) || b.contains(a)) continue;
    const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (w > 4 && h > 4) add('overlap', a, 'overlaps ' + b.tagName.toLowerCase() + ' by ' + Math.round(w) + 'x' + Math.round(h));
  }
  for (const img of document.querySelectorAll('img')) if (img.complete && img.naturalWidth === 0 && vis(img)) add('broken_image', img, img.getAttribute('src') || '');
  const lum = (c) => { const m = c.match(/[\d.]+/g); if (!m) return null; const [r, g, b] = m.slice(0, 3).map(v => { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const alpha = (c) => { const m = c.match(/[\d.]+/g); return m && m.length > 3 ? parseFloat(m[3]) : 1; };
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e);
      if (s.backgroundImage && s.backgroundImage !== 'none') return null; if (alpha(s.backgroundColor) > 0.9) return s.backgroundColor; } return 'rgb(255, 255, 255)'; };
  let checked = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (checked > 300) break;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own || !vis(el)) continue;
    checked++;
    const s = getComputedStyle(el), size = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
    if (mobile && size < 12) add('tiny_text', el, size + 'px');
    if (el.scrollWidth > el.clientWidth + 2 && ['hidden', 'clip'].includes(s.overflowX) && el.children.length === 0) add('clipped_text', el, el.innerText.slice(0, 60));
    const bg = bgOf(el); if (!bg) continue;
    const L1 = lum(s.color), L2 = lum(bg); if (L1 === null || L2 === null || alpha(s.color) < 0.5) continue;
    const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const need = (size >= 24 || (bold && size >= 18.66)) ? 3 : 4.5;
    if (ratio < need) add('low_contrast', el, ratio.toFixed(2) + ':1 (needs ' + need + ')');
  }
  return {findings: F, text_elements: checked, controls: controls.length, scroll_width: doc.scrollWidth};
}"""
# 2026-12-30, the owner's live one-page site: at the start of the scroll the hero's title and buttons were drawn over the
# sticky top bar. A top bar is what is sticky or fixed at the top, wide and low; the page is scrolled and the browser is asked
# what is on top at points of the bar. Another bar, and anything inside a fixed element (a menu, a dialog, a floating button),
# may cover it; content that scrolls may not, nor may its words show through a see-through bar.
HEADER_AUDIT = r"""() => {
  const vw = innerWidth, vh = innerHeight, root = document.documentElement, body = document.body;
  const label = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/)[0] : '');
  const shown = (e) => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const faint = (e) => { let o = 1; for (let a = e; a; a = a.parentElement) o *= parseFloat(getComputedStyle(a).opacity); return o < 0.2; };
  const alpha = (c) => { const m = c.match(/[\d.]+/g); return !m ? 0 : m.length > 3 ? parseFloat(m[3]) : 1; };
  const painted = (s) => s.backgroundImage !== 'none' || alpha(s.backgroundColor) > 0.1 || (!!s.backdropFilter && s.backdropFilter !== 'none');
  const backed = (e) => painted(getComputedStyle(e)) || ['::before', '::after'].some(p => { const s = getComputedStyle(e, p); return s.content !== 'none' && painted(s); });
  const MEDIA = ['IMG', 'VIDEO', 'CANVAS', 'INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'SVG'];
  const textRects = (e) => [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim())
    .flatMap(n => { const g = document.createRange(); g.selectNodeContents(n); return [...g.getClientRects()]; });
  // a closed menu (max-height:0, a 0fr row, clip-path, inert) is laid out but shows nothing: the point must hit the element
  const live = (e, r) => !e.closest('[inert]') && document.elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2).includes(e);
  const content = (bar) => [bar, ...bar.querySelectorAll('*')].filter(shown)
    .flatMap(e => (MEDIA.includes(e.tagName.toUpperCase()) ? [e.getBoundingClientRect()] : textRects(e)).filter(r => r.width > 1 && r.height > 1 && live(e, r)));
  const free = document.createElement('style'); free.textContent = '*, *::before, *::after { pointer-events: auto !important; }';
  document.head.appendChild(free);                                     // every element answers elementsFromPoint
  const bars = [...body.querySelectorAll('*')].filter(e => { const s = getComputedStyle(e);
    if ((s.position !== 'fixed' && s.position !== 'sticky') || !shown(e) || parseInt(s.zIndex) < 0 || e.closest('[aria-hidden="true"]')) return false;
    const r = e.getBoundingClientRect(); return r.top <= 4 && r.top >= -4 && r.bottom > 20 && r.width >= vw * 0.6 && r.height <= vh * 0.35 && content(e).length > 0; });
  if (!bars.length) { free.remove(); return []; }
  const inside = (r, x, y) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  const paints = (e, x, y) => { if (!shown(e) || faint(e)) return false;
    if (e.closest('svg') || MEDIA.includes(e.tagName.toUpperCase())) return true;
    return painted(getComputedStyle(e)) || textRects(e).some(r => inside(r, x, y)); };
  const up = (e, test) => { for (let a = e; a && a !== body && a !== root; a = a.parentElement) if (test(a)) return a; return null; };
  const HEAD = 'header, nav, [data-148-part="header"]';
  const header = (e) => e.matches(HEAD) || !!e.querySelector(HEAD) || !!e.closest('header');
  const found = [];
  for (const bar of bars) {
    const r = bar.getBoundingClientRect(), own = content(bar);
    // the painted part of the bar: all of it when it or a wrapper has a background, else its painted boxes and its content
    const boxes = [...own];
    if (up(bar, backed)) boxes.push(r);
    for (const e of bar.querySelectorAll('*')) if (shown(e) && backed(e) && live(e, e.getBoundingClientRect())) { const b = e.getBoundingClientRect();
      const round = Math.min(parseFloat(getComputedStyle(e).borderTopLeftRadius) || 0, b.height / 2);
      boxes.push({left: b.left + round, right: b.right - round, top: b.top, bottom: b.bottom}); }
    const points = [];
    for (let i = 0; i < 16; i++) for (const q of [0.2, 0.5, 0.8]) points.push([r.left + r.width * (i + 0.5) / 16, r.top + r.height * q]);
    for (const b of own.slice(0, 20)) for (const p of [0.25, 0.5, 0.75]) for (const q of [0.25, 0.5, 0.75])
      points.push([b.left + (b.right - b.left) * p, b.top + (b.bottom - b.top) * q]);
    for (const [x, y] of points) {
      if (x < 0 || x >= vw || y < 0 || y >= vh || !boxes.some(b => inside(b, x, y))) continue;
      const stack = document.elementsFromPoint(x, y);
      const hit = stack.find(e => bar.contains(e) || e.contains(bar) || paints(e, x, y));
      if (!hit || hit === root || hit === body || (hit !== bar && hit.contains(bar))) continue;
      if (!bar.contains(hit)) {
        if (up(hit, a => getComputedStyle(a).position === 'fixed') || bars.some(o => o !== bar && o.contains(hit))) continue;
        const row = up(hit, a => getComputedStyle(a).position === 'sticky');
        if (row && !header(row) && !header(bar)) continue;             // sticky sections that stack over one another
        found.push({bar: label(bar), kind: 'over', who: label(hit)}); break;
      }
      const under = stack.find(e => !bar.contains(e) && !e.contains(bar) && !faint(e));
      let solid = 0;
      for (const e of stack) { if (e === under) break;              // what lies below the passing text backs nothing
        if (!bar.contains(e) && !(e !== body && e !== root && e.contains(bar))) continue;
        for (const s of [getComputedStyle(e), getComputedStyle(e, '::before'), getComputedStyle(e, '::after')]) {
          if (s.backgroundImage !== 'none' || (s.backdropFilter && s.backdropFilter !== 'none')) solid = 1;
          solid = Math.max(solid, alpha(s.backgroundColor) * parseFloat(getComputedStyle(e).opacity)); } }
      if (solid < 0.6 && scrollY >= r.height && under && !up(under, a => getComputedStyle(a).position === 'fixed') && shown(under)
          && textRects(under).some(t => inside(t, x, y))) {
        found.push({bar: label(bar), kind: 'through', who: label(under)}); break; }
    }
  }
  free.remove();
  return found;
}"""


def header_scan(page):
    """The top bars of the open page at the start of the scroll and further down. A finding is read twice, the second time after
    a moment: a bar that fades its background in is not judged mid-way."""
    found = {}
    top = page.evaluate("document.documentElement.scrollHeight - innerHeight")
    high = page.evaluate("innerHeight")
    for y in sorted({min(v, max(top, 0)) for v in [8, 40, 100, 180, 280, 400, 550, 700] + [high * k // 2 for k in range(2, 13)]}):
        page.evaluate("y => window.scrollTo({top: y, behavior: 'instant'})", y)
        page.wait_for_timeout(120)
        if page.evaluate(HEADER_AUDIT):
            page.wait_for_timeout(700)
            for hit in page.evaluate(HEADER_AUDIT):
                found.setdefault((hit["bar"], hit["kind"]), (hit["who"], y))
    page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    words = {"over": "%s is painted over this sticky/fixed top bar at scroll %dpx: give the bar a z-index above every layer of the page",
             "through": "the text of %s is read through this see-through top bar at scroll %dpx: give the bar an opaque background"}
    return [{"kind": "header_covered", "at": bar, "detail": words[kind] % (who, y)}
            for (bar, kind), (who, y) in list(found.items())[:4]]


LIM = @FLOAT_LIMITS@
EXEMPT = @FLOAT_EXEMPT@
import threading
# Not the LINKS of FULL_SCRIPT (the reviewers' pages: the menu's links only, at most five, a picture of each): this scan must
# reach the pages where a float can cover a call to action, which are also linked from the body and the footer, so it
# reads every same-origin link (menu first), skips files that are not pages, and is bounded by max_pages instead.
FLOAT_LINKS = r"""() => { const seen = [];
  const add = (a) => { let u; try { u = new URL(a.getAttribute('href'), location.href); } catch (e) { return; }
    if (u.origin !== location.origin || /^(tel|mailto):/i.test(a.getAttribute('href') || '')) return;
    const last = u.pathname.split('/').pop();
    if (last.includes('.') && !/\.html?$/i.test(last)) return;
    if (!seen.includes(u.pathname)) seen.push(u.pathname); };
  for (const a of document.querySelectorAll('header a[href], nav a[href]')) add(a);
  for (const a of document.querySelectorAll('a[href]')) add(a);
  return seen; }"""
FLOAT_AUDIT = r"""(cfg) => {
  const vw = innerWidth, vh = innerHeight, doc = document.documentElement;
  const SEL = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button]';
  const label = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/)[0] : '');
  const alive = (el) => { for (let e = el; e && e !== doc; e = e.parentElement) { const s = getComputedStyle(e);
    if (s.display === 'none' || parseFloat(s.opacity || '1') <= 0.05 || (e === el && s.visibility === 'hidden')) return false; } return true; };
  // content inside a fixed or sticky element A does not scroll with the document, so scrolling cannot clear it of another
  // float B: it is judged against every OTHER float, with no scroll clearance. Content under a pointer-events:none ancestor
  // inside A is not judged (a click and the hit test pass through it to what lies beneath, as game_kit's #rotate does).
  // floatOf: the float that holds el (null when el scrolls with the document), 'cut' when it is a float the limits left out.
  const floatOf = (el) => { for (let e = el; e && e !== doc; e = e.parentElement) {
      const f = floats.find(x => x.el === e); if (f) return f.el;
      const p = getComputedStyle(e).position; if (p === 'fixed' || p === 'sticky') return 'cut'; } return null; };
  const passesThrough = (el) => { for (let e = el; e && e !== doc; e = e.parentElement) if (getComputedStyle(e).pointerEvents === 'none') return true; return false; };
  const limitsHit = [];
  const floats = []; let walked = 0;
  for (const el of document.body.querySelectorAll('*')) {
    if (++walked > cfg.max_elements) { limitsHit.push('elements'); break; }
    const p = getComputedStyle(el).position;
    if (p !== 'fixed' && p !== 'sticky') continue;
    if (cfg.exempt.some(sel => el.matches(sel))) continue;
    if (floats.some(f => f.el.contains(el))) continue;
    if (floats.length >= cfg.max_floats) { limitsHit.push('floats'); break; }
    floats.push({el, pos: p});
  }
  window.scrollTo({top: 0, left: 0, behavior: 'instant'});
  const texts = []; const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = n.textContent.replace(/\s+/g, ' ').trim(); if (!t) continue;
    const par = n.parentElement;
    if (!par || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA|OPTION)$/.test(par.tagName) || par.closest(SEL) || !alive(par)) continue;
    const fa = floatOf(par); if (fa === 'cut' || (fa && passesThrough(par))) continue;
    if (texts.length >= cfg.max_text) { limitsHit.push('text'); break; }
    const rg = document.createRange(); rg.selectNodeContents(n);
    const rs = [...rg.getClientRects()].filter(r => r.width >= 2 && r.height >= 2);
    if (!rs.length) continue;
    texts.push({n, t, par, fa, top: Math.min(...rs.map(r => r.top)) + scrollY, bottom: Math.max(...rs.map(r => r.bottom)) + scrollY});
  }
  const controls = [...document.querySelectorAll(SEL)].filter(el => { if (!alive(el)) return false; const fa = floatOf(el);
    return !(fa === 'cut' || (fa && passesThrough(el))); });
  if (controls.length > cfg.max_controls) { limitsHit.push('controls'); controls.length = cfg.max_controls; }
  const maxY = Math.max(0, doc.scrollHeight - vh), stepPx = Math.max(1, Math.round(vh * cfg.step_fraction));
  const ys = []; for (let y = 0; y < maxY && ys.length < cfg.max_steps - 1; y += stepPx) ys.push(y);
  if (ys.length >= cfg.max_steps - 1 && ys[ys.length - 1] + stepPx < maxY) limitsHit.push('steps');
  if (ys[ys.length - 1] !== maxY) ys.push(maxY);
  // a target can be scrolled clear of a float that stays at viewport box fr when some scroll position shows the whole
  // target (doc rows tt..tb) above or below the float, with at least clear_gap_px between the target and the viewport's
  // edge (a line squeezed into the strip between the float and the screen's edge is not clear); the float itself is
  // compared edge to edge. A target taller than half the viewport is not judged.
  const clearable = (tt, tb, fr) => {
    const lo = Math.min(maxY, Math.max(0, tb - vh + cfg.clear_gap_px)), hi = Math.max(0, Math.min(maxY, tt - cfg.clear_gap_px));
    if (lo > hi + 0.5) return true;
    return Math.max(lo, tb - fr.t) <= hi + 0.5 || lo <= Math.min(hi, tt - fr.b) + 0.5;
  };
  const found = new Map();
  const keep = (key, at, make) => { const e = found.get(key); if (e) e.count++; else found.set(key, {at, count: 1, detail: make()}); };
  const snip = (s) => s.length > 40 ? s.slice(0, 40) + '...' : s;
  const padOf = (el) => parseFloat(getComputedStyle(el).paddingBottom) || 0;
  // the bottom padding the content under a float really has: the largest padding-bottom on its own chain of ancestors
  const chainPad = (el) => { let m = 0; for (let e = el; e; e = e.parentElement) m = Math.max(m, padOf(e)); return m; };
  for (let yi = 0; yi < ys.length; yi++) {
    window.scrollTo({top: ys[yi], left: 0, behavior: 'instant'});
    const sy = window.scrollY, last = yi === ys.length - 1;
    for (let fi = 0; fi < floats.length; fi++) {
      const F = floats[fi].el, fixed = floats[fi].pos === 'fixed';
      if (!alive(F)) continue;
      const rr = F.getBoundingClientRect();
      const fr = {l: Math.max(0, rr.left), t: Math.max(0, rr.top), r: Math.min(vw, rr.right), b: Math.min(vh, rr.bottom)};
      if (fr.r - fr.l < 2 || fr.b - fr.t < 2) continue;
      const dims = Math.round(rr.width) + 'x' + Math.round(rr.height), who = floats[fi].pos + ' ' + dims;
      const bar = rr.width >= 0.9 * vw && rr.height < 0.5 * vh, overlay = rr.width >= 0.9 * vw && rr.height >= 0.5 * vh;
      if (yi === 0 && fixed && !bar && !overlay && (F.textContent || '').trim().length <= cfg.button_text_max && (rr.width > cfg.max_float_px || rr.height > cfg.max_float_px))
        keep(fi + '|size', label(F), () => 'floating ' + who + 'px is larger than ' + cfg.max_float_px + 'px: a floating button is small (at most ' + cfg.max_float_px + 'px) and sits in a corner');
      // the padding is judged only where content really lies under the float at the end of the page
      let padEl = null; const padCand = last && fixed && !bar && !overlay && fr.t >= vh * 0.5;
      const hits = (r) => { const ox = Math.min(r.right, fr.r) - Math.max(r.left, fr.l), oy = Math.min(r.bottom, fr.b) - Math.max(r.top, fr.t);
        if (ox <= 2 || oy <= 2) return 0;
        const hit = document.elementFromPoint(Math.max(r.left, fr.l) + ox / 2, Math.max(r.top, fr.t) + oy / 2);
        return hit && (hit === F || F.contains(hit)) ? Math.round(ox) + 'x' + Math.round(oy) : 0; };
      for (const c of controls) {
        if (F.contains(c) || c.contains(F)) continue;
        const r = c.getBoundingClientRect();
        if (r.width < 1 || r.height < 1 || r.height > vh * 0.5) continue;
        const o = hits(r); if (!o) continue;
        if (padCand && !padEl) padEl = c;
        const stuck = !clearable(r.top + sy, r.bottom + sy, fr);
        if (yi !== 0 && !stuck) continue;
        keep(fi + '|control', label(F), () => who + 'px covers the control ' + label(c) + ' "' + snip((c.innerText || c.getAttribute('aria-label') || c.value || '').trim()) + '" by ' + o + ' at scroll ' + Math.round(sy) + 'px, ' + (stuck ? 'and it cannot be scrolled clear of it' : 'in the first view'));
      }
      const slack = vh * 0.25;
      for (const t of texts) {
        if (F.contains(t.n) || (!t.fa && (t.bottom < sy + fr.t - slack || t.top > sy + fr.b + slack))) continue;
        const rg = document.createRange(); rg.selectNodeContents(t.n);
        for (const r of [...rg.getClientRects()].slice(0, 8)) {
          if (r.width < 2 || r.height < 2 || r.height > vh * 0.5) continue;
          const o = hits(r); if (!o) continue;
          if (padCand && !padEl) padEl = t.par;
          if (!t.fa && clearable(r.top + sy, r.bottom + sy, fr)) continue;
          keep(fi + '|text', label(F), () => who + 'px covers the text "' + snip(t.t) + '" by ' + o + ' at scroll ' + Math.round(sy) + 'px, and it cannot be scrolled clear of it');
          break;
        }
      }
      if (padEl && chainPad(padEl) < rr.height - 1)
        keep(fi + '|padding', label(F), () => 'no bottom padding for it: the content under it (' + label(padEl) + ') has ' + Math.round(chainPad(padEl)) + 'px of bottom padding, less than the float height ' + Math.round(rr.height) + 'px, so it cannot scroll clear');
    }
  }
  window.scrollTo({top: 0, left: 0, behavior: 'instant'});
  const truncated = Math.max(0, found.size - 6);
  const findings = [...found.values()].slice(0, 6).map(e => ({kind: 'float_overlap', at: e.at,
    detail: ('[' + cfg.page + '] ' + e.detail + (e.count > 1 ? ' (' + e.count + ' places)' : '')).slice(0, 260)}));
  return {findings, truncated, floats: floats.length, steps: ys.length, texts: texts.length, controls: controls.length, max_y: maxY, limits_hit: limitsHit};
}"""
class ScanError(Exception):
    """The scan's own answer was not what it must be: the whole scan is NOT_RUN, never a page skipped."""


SCAN = {"status": "OK", "pages": [], "skipped": [], "more_pages": 0, "floats": 0, "steps": 0, "limits_hit": [], "truncated": 0, "findings": []}
WHERE = {"page": None, "todo": []}
EMIT = threading.Lock()
EMITTED = []


def kill_tree():
    # the browser and its driver hold this script's stdout open: end every descendant, or the caller waits for the pipe
    me = os.getpid(); kids = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                kids.setdefault(int(open("/proc/%s/stat" % d).read().rsplit(")", 1)[1].split()[1]), []).append(int(d))
            except Exception:
                pass
    todo = list(kids.get(me, []))
    while todo:
        pid = todo.pop()
        todo.extend(kids.get(pid, []))
        try:
            os.kill(pid, 9)
        except Exception:
            pass


def emit():
    with EMIT:
        if EMITTED:
            return
        EMITTED.append(1)
        for e in out["console"][:5]:
            out["findings"].append({"kind": "console_error", "detail": e, "at": ""})
        shot = out.pop("screenshot", None)
        if shot:
            print("OMNI_VISUAL_SHOT " + shot)
        print("OMNI_VISUAL_QA " + json.dumps(out, ensure_ascii=False), flush=True)


def watchdog():
    # a page whose script never ends (a busy loop) blocks the scan for good; the sandbox stops this whole run at 150 s and
    # the report would be lost. The wall clock ends the scan here, named, and reports what was measured before it.
    if EMITTED:
        return
    SCAN["status"] = "PARTIAL" if SCAN["pages"] else "NOT_RUN"
    SCAN["reason"] = "hard wall clock of %s s: page %s did not answer the scan; not reached: %s" % (
        LIM["hard_wall_s"], WHERE["page"], ", ".join(WHERE["todo"]) or "none")
    out["float_scan"] = SCAN
    out["findings"].extend(SCAN.pop("findings", [])[:20])
    emit()
    try:
        srv.terminate()
    except Exception:
        pass
    kill_tree()
    os._exit(0)


def float_scan(browser):
    """float_overlap (see the module docstring): "/" and the pages its own links reach, scrolled in viewport steps.
    Fills SCAN: status OK | PARTIAL (a page or a bound was not covered, named) | NOT_RUN (the home page could not be
    scanned, named). Never raises, never returns a pass for what it did not measure."""
    scan = SCAN
    t0 = time.time()
    wall = threading.Timer(LIM["hard_wall_s"], watchdog)
    wall.daemon = True
    wall.start()
    try:
        ctx = browser.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2],
                                  device_scale_factor=1, locale="he-IL", reduced_motion="reduce")
        pg = ctx.new_page()
        pg.goto(base + "/", wait_until="load", timeout=15000)
        pg.wait_for_timeout(600)
        home = pg.evaluate("() => location.pathname")
        links = [x for x in pg.evaluate(FLOAT_LINKS) if x not in (home, "/", "/index.html")]
        paths = [home] + links[:LIM["max_pages"] - 1]
        scan["more_pages"] = max(0, len(links) - (LIM["max_pages"] - 1))
        for i, path in enumerate(paths):
            WHERE["page"], WHERE["todo"] = path, paths[i + 1:]
            try:
                if i:
                    if time.time() - t0 > LIM["budget_s"]:
                        scan["skipped"].append({"page": path, "reason": "time budget"}); scan["status"] = "PARTIAL"; continue
                    try:
                        resp = pg.goto(base + path, wait_until="load", timeout=LIM["page_timeout_ms"])
                    except Exception as e:
                        if "ERR_HTTP_RESPONSE_CODE_FAILURE" not in str(e):      # an error status with no body: the site's own broken link
                            raise
                        scan["skipped"].append({"page": path, "reason": "HTTP error status"}); continue
                    ctype = (resp.headers.get("content-type", "") if resp else "")
                    if resp is None or resp.status >= 400 or "html" not in ctype:
                        scan["skipped"].append({"page": path, "reason": "HTTP %s %s" % (resp.status if resp else "-", ctype[:30])}); continue
                    pg.wait_for_timeout(500)
                r = pg.evaluate(FLOAT_AUDIT, dict(LIM, page=path, exempt=EXEMPT))
                good = r["findings"] if isinstance(r, dict) and isinstance(r.get("findings"), list) else None
                if good is None or any(not (isinstance(f, dict) and f.get("kind") == "float_overlap" and isinstance(f.get("detail"), str)
                                            and isinstance(f.get("at"), str)) for f in good):
                    raise ScanError("the scan of %s returned findings that are not float_overlap findings" % path)
                scan["pages"].append(path)
                scan["findings"].extend(good)
                scan["truncated"] += int(r.get("truncated") or 0)
                scan["floats"] += r["floats"]; scan["steps"] += r["steps"]
                for h in r["limits_hit"]:
                    if h not in scan["limits_hit"]:
                        scan["limits_hit"].append(h)
            except Exception as e:
                if i == 0 or isinstance(e, ScanError):
                    raise
                scan["skipped"].append({"page": path, "reason": ("%s: %s" % (type(e).__name__, e))[:160]}); scan["status"] = "PARTIAL"
        if scan["limits_hit"] and scan["status"] == "OK":
            scan["status"] = "PARTIAL"
        ctx.close()
    except Exception as e:
        scan["status"] = "NOT_RUN"
        scan["reason"] = ("%s: %s" % (type(e).__name__, e))[:200]
    wall.cancel()
    scan["truncated"] += max(0, len(scan["findings"]) - 20)          # 6 findings a page and 20 in all are kept; the rest is counted
    scan["findings"] = scan["findings"][:20]
    return scan
out = {"viewport": sys.argv[1], "console": [], "findings": [], "screenshot": None}
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                          args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    ctx = b.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2],
                        device_scale_factor=1, locale="he-IL")
    page = ctx.new_page()
    # "Failed to load resource" console lines are replaced by the exact failed
    # request below; the browser's own /favicon.ico probe is not the product's.
    page.on("console", lambda m: m.type == "error" and not m.text.startswith("Failed to load resource")
            and out["console"].append(m.text[:200]))
    def on_resp(r):
        if r.status >= 400 and r.url.startswith(base) and not r.url.split("?")[0].endswith("/favicon.ico"):
            out["console"].append(("%s %s -> %s" % (r.request.method, r.url[len(base):], r.status))[:200])
    page.on("response", on_resp)
    page.on("pageerror", lambda e: out["console"].append(("uncaught: " + str(e))[:200]))
    page.goto(base + "/", wait_until="load", timeout=15000)
    page.wait_for_timeout(1200)
    audit = page.evaluate(AUDIT, VIEW[2])
    out.update(audit)
    for q in (50, 30, 15):
        shot = page.screenshot(type="jpeg", quality=q, full_page=False)
        if len(shot) * 4 // 3 < 70000:
            out["screenshot"] = base64.b64encode(shot).decode()
            break
    out["findings"].extend(header_scan(page))
    ctx.close()          # the audited page stops listening: what the scan's time lets it log is not this page's console
    out["float_scan"] = float_scan(b)
    out["findings"].extend(out["float_scan"].pop("findings"))
    b.close()
srv.terminate()
emit()
'''
_SCRIPT_TEMPLATE = SCRIPT


def build_script(**limits) -> str:
    """The in-sandbox script with its float limits (FLOAT_LIMITS, overridden by `limits`; tests shorten them to reach a bound)."""
    return _SCRIPT_TEMPLATE.replace('@FLOAT_LIMITS@', repr(float_limits(limits))).replace('@FLOAT_EXEMPT@', repr(FLOAT_EXEMPT))


SCRIPT = build_script()


# ---- the whole site, for the reviewers (the owner, 2026-12-01) --------------------------------------------------------------
# The reviewers (design_review, g_apple.reviewers) judged a site by the first screen of its home page: two pictures. The
# owner's build "גלידה של מאיה" was approved that way and was amateur below the fold and on every other page.
# OMNI_REVIEW_FULL_PAGE = off | on (default off: as it was; any other value raises). On, after the two-viewport check
# passed, every page of the site -- the home page and the pages its menu links, at most MAX_FULL_PAGES -- is captured WHOLE at
# both viewports, and the reviewers get those pictures in place of the two first screens.
#
# One picture per page and viewport, a SHEET: the whole page, top to bottom, cut into columns that sit side by side from
# left to right (the first column is the top of the page), so a tall page stays readable where one tall picture would be
# shrunk to nothing by the model. A page too tall for the sheet at its smallest column is cut at the sheet's end, and the
# evidence says so (`cut`). The sandbox returns at most 100,000 characters of output, so each sheet is its own browser
# run: what this costs is up to 2 x MAX_FULL_PAGES sandbox browser runs a round, and more picture tokens in each review
# call -- which is why it is a flag. Nothing is reviewed silently less: a sheet that could not be made is named in the
# evidence, and when none could, the reviewers get the first screens and are told so, as before.
FULL_PAGE_FLAG = 'OMNI_REVIEW_FULL_PAGE'
FULL_PAGE_MODES = ('off', 'on')
MAX_FULL_PAGES = 5                   # the home page and four more
SHEET_W, SHEET_H = 1440, 1500
SHOT_LIMIT = 70000                   # base64 characters of one picture: the sandbox returns the last 100,000 of stdout
# column widths tried in order, per viewport: the widest at which the whole page fits the sheet
SHEET_COLUMNS = {'desktop': (720, 480, 360), 'mobile': (390, 360, 288, 240)}


def full_page_mode() -> str:
    """OMNI_REVIEW_FULL_PAGE: off | on. Any other value raises; never a silent default."""
    value = os.environ.get(FULL_PAGE_FLAG, 'off').strip().lower()
    if value not in FULL_PAGE_MODES:
        raise ValueError(f'{FULL_PAGE_FLAG} must be one of {FULL_PAGE_MODES}, not {value!r}')
    return value


# Runs inside the sandbox; argv[1] = viewport name, argv[2] = index of the page in the site's page list. Free of omni_prod imports.
FULL_SCRIPT = r"""
import base64, json, math, os, subprocess, sys, time, urllib.request
VIEW = {"desktop": (1440, 900, False), "mobile": (390, 844, True)}[sys.argv[1]]
INDEX = int(sys.argv[2])
MAX_PAGES, SHEET_W, SHEET_H, LIMIT = %(max_pages)d, %(sheet_w)d, %(sheet_h)d, %(limit)d
COLUMNS = %(columns)s[sys.argv[1]]
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%%d" %% port
for _ in range(60):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); break
    except Exception:
        time.sleep(0.5)
LINKS = '''() => { const seen = [];
  for (const sel of ['header nav a[href]', 'nav a[href]']) {
    for (const a of document.querySelectorAll(sel)) { let u; try { u = new URL(a.getAttribute('href'), location.href); } catch (e) { continue; }
      if (u.origin !== location.origin) continue; if (!seen.includes(u.pathname)) seen.push(u.pathname); }
    if (seen.length) break; }
  return seen; }'''
out = {"viewport": sys.argv[1], "index": INDEX, "pages": [], "more_pages": 0, "page": None, "sheet": None, "error": None}
shot = None
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                          args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    try:
        # reduced motion: a whole-page picture scrolls the page, and a site that reveals its sections on scroll (the
        # section library's motion.js) would be photographed with everything below the first screen still hidden
        ctx = b.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2],
                            device_scale_factor=1, locale="he-IL", reduced_motion="reduce")
        page = ctx.new_page()
        page.goto(base + "/", wait_until="load", timeout=15000)
        page.wait_for_timeout(600)
        home = page.evaluate("() => location.pathname")
        paths = [home] + [x for x in page.evaluate(LINKS) if x not in (home, "/", "/index.html")]
        out["pages"], out["more_pages"] = paths[:MAX_PAGES], max(0, len(paths) - MAX_PAGES)
        if INDEX < len(out["pages"]):
            path = out["pages"][INDEX]
            if INDEX:
                page.goto(base + path, wait_until="load", timeout=15000)
                page.wait_for_timeout(600)
            height = int(page.evaluate("() => Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0)"))
            whole = base64.b64encode(page.screenshot(type="jpeg", quality=72, full_page=True)).decode()
            cw, cols = COLUMNS[-1], SHEET_W // COLUMNS[-1]
            for w in COLUMNS:                       # the widest column at which the whole page fits the sheet
                if height * w / VIEW[0] <= (SHEET_W // w) * SHEET_H:
                    cw, cols = w, SHEET_W // w
                    break
            scaled = height * cw / VIEW[0]
            used = max(1, min(cols, math.ceil(scaled / SHEET_H)))
            sheet_h = SHEET_H if used > 1 else max(200, min(SHEET_H, math.ceil(scaled)))
            html = ("<!doctype html><html><head><style>html,body{margin:0;background:#fff}body{display:flex}"
                    ".c{flex:none;width:%%dpx;height:%%dpx;background-image:url(data:image/jpeg;base64,%%s);background-size:%%dpx auto;"
                    "background-repeat:no-repeat}</style></head><body>%%s</body></html>") %% (
                cw, sheet_h, whole, cw,
                "".join('<div class="c" style="background-position:0 -%%dpx"></div>' %% (i * SHEET_H) for i in range(used)))
            sheet = b.new_context(viewport={"width": cw * used, "height": sheet_h}, device_scale_factor=1).new_page()
            sheet.set_content(html, wait_until="load")
            sheet.wait_for_timeout(200)
            quality = None
            for q in (55, 40, 28, 18, 10):
                candidate = sheet.screenshot(type="jpeg", quality=q, full_page=False)
                if len(candidate) * 4 // 3 < LIMIT:
                    shot, quality = base64.b64encode(candidate).decode(), q
                    break
            out["page"] = path
            out["sheet"] = {"columns": used, "column_px": cw, "page_px": [VIEW[0], height], "quality": quality,
                            "cut": scaled > cols * SHEET_H, "bytes": len(shot) * 3 // 4 if shot else 0}
            if shot is None:
                out["error"] = "the sheet is larger than the sandbox returns at the lowest quality"
    except Exception as e:
        out["error"] = ("%%s: %%s" %% (type(e).__name__, e))[:300]
    b.close()
srv.terminate()
if shot:
    print("OMNI_VISUAL_FULL_SHOT " + shot)
print("OMNI_VISUAL_FULL " + json.dumps(out, ensure_ascii=False))
""" % {'max_pages': MAX_FULL_PAGES, 'sheet_w': SHEET_W, 'sheet_h': SHEET_H, 'limit': SHOT_LIMIT,
       'columns': json.dumps(SHEET_COLUMNS)}


def parse_full(stdout: str) -> tuple[dict | None, bytes | None]:
    report, shot = None, None
    for line in str(stdout).splitlines():
        if line.startswith('OMNI_VISUAL_FULL '):
            try:
                report = json.loads(line[len('OMNI_VISUAL_FULL '):])
            except ValueError:
                report = None
        elif line.startswith('OMNI_VISUAL_FULL_SHOT '):
            try:
                shot = base64.b64decode(line[len('OMNI_VISUAL_FULL_SHOT '):], validate=True)
            except (ValueError, base64.binascii.Error):
                shot = None
    if not (isinstance(report, dict) and isinstance(report.get('pages'), list)):
        return None, None
    return report, shot


def full_page_shots(repository, run) -> tuple[list[dict], dict]:
    """([{'page', 'viewport', 'image': jpeg bytes, 'cut'}], evidence) of every page of the site at both viewports. Bounded:
    at most MAX_FULL_PAGES pages x 2 viewports runs. A run that fails or returns no sheet is named in the evidence's
    `not_captured` with its reason; the pages past the bound are counted in `more_pages`. Never raises for a failed run
    (a cancel, a deadline or a budget stop still ends the build)."""
    from .verification_verdict import reraise_control
    shots, sheets, missed = [], [], []
    pages: list[str] | None = None
    more = 0
    for name in VIEWPORTS:
        count = 1 if pages is None else len(pages)
        index = 0
        while index < min(count, MAX_FULL_PAGES):          # bounded: MAX_FULL_PAGES runs per viewport
            try:
                staged, argv = staged_script(repository, 'visual_full', FULL_SCRIPT, name, str(index))
                result = run(staged, argv, f'visual-full-{name}-{index}', profile=BROWSER_PROFILE)
                data, shot = parse_full(result.get('stdout', ''))
                why = None if data is not None else 'no full-page report'
            except Exception as exc:
                reraise_control(exc)
                data, shot, why = None, None, f'{type(exc).__name__}: {exc}'[:200]
            if data is None:
                missed.append({'viewport': name, 'index': index, 'reason': why})
                index += 1
                continue
            if pages is None:
                pages = [str(p) for p in data['pages']]        # the site's pages as the first run found them
                more = int(data.get('more_pages') or 0) + max(0, len(pages) - MAX_FULL_PAGES)
                count = len(pages)
            path = data.get('page')
            if not shot or not path:
                missed.append({'viewport': name, 'index': index, 'page': path,
                               'reason': data.get('error') or 'no sheet was returned'})
            else:
                sheet = data.get('sheet') or {}
                shots.append({'page': str(path), 'viewport': name, 'image': shot, 'cut': bool(sheet.get('cut'))})
                sheets.append({'page': str(path), 'viewport': name, 'bytes': len(shot), **{k: sheet.get(k) for k in (
                    'columns', 'column_px', 'page_px', 'quality', 'cut')}})
            index += 1
    status = 'CAPTURED' if shots and not missed else ('PARTIAL' if shots else 'NOT_RUN')
    return shots, {'status': status, 'pages': pages or [], 'more_pages': more, 'sheets': sheets, 'not_captured': missed}


# ---- motion: the page as a visitor who scrolls sees it (PR-1 of the visual plan, 2026-12-04) ---------------------------------
# The two-viewport check above opens "/" and never scrolls, and the whole-page capture asks for reduced motion, so nothing
# measured that the section library's motion (vendor/motion.js: the sections fade in after the first scroll, the hero photo
# moves with it) runs at all, or that it never leaves content hidden. OMNI_VISUAL_MOTION = off | warn (default warn; any other
# value raises). On warn, one more browser run walks the page to its end at both viewports, and once more with reduced
# motion, and records what it measured in the evidence as `motion` (evidence key visual_qa.motion). It never fails a build:
# the checks are reported, not enforced, until stored builds show they hold. A run that could not measure is NOT_RUN with
# its reason, never PASS. Content left hidden at the end of the page is named first, in `content_hidden` and `alerts`.
#
#   reveal          after the first scroll at least one [data-reveal] element was hidden, and later shown in full
#   end_visible     after scrolling to the end every [data-reveal] element is at opacity 1 (content never stays hidden)
#   parallax        a [data-parallax] element's transform changes when the page scrolls
#   reduced_motion  with reduced motion: no animation (document.getAnimations()), nothing hidden, no transform moved,
#                   and, when gsap is on the page, gsap's global timeline holds no tween of a page element (its
#                   own delayed calls -- ScrollTrigger's refresh -- move nothing and are not counted)
# Limits (recorded in the evidence as `limits`): document.getAnimations() sees CSS animations and transitions and the Web
# Animations API only. An animation driven by GSAP or by requestAnimationFrame writes inline styles frame by frame and is
# invisible to it. GSAP is read from gsap.globalTimeline.getChildren(), once per frame for the first MOTION_LOAD_WATCH_MS
# after the page loads and at every scroll sample; a tween that starts and ends outside those moments is not seen. A
# requestAnimationFrame loop of the site's own is not seen at all: under reduced motion it shows only where it hides a
# [data-reveal] element or moves a [data-parallax] element. The walk opens "/" alone.
#   no_h_scroll     the page never scrolls sideways while it moves
MOTION_FLAG = 'OMNI_VISUAL_MOTION'
MOTION_MODES = ('off', 'warn')
MOTION_CHECKS = ('reveal', 'end_visible', 'parallax', 'reduced_motion', 'no_h_scroll')
MOTION_BUDGET_S = 60            # the walks of one run, after the server answered; the browser sandbox stops a run at 150 s
MOTION_MAX_STEPS = 40           # scroll steps of one walk
MOTION_LOAD_WATCH_MS = 4000     # the first seconds after the page loads, in which gsap's timeline is read once per frame
MOTION_LIMITS = ('document.getAnimations() does not see GSAP or requestAnimationFrame animation',
                 'gsap is read from gsap.globalTimeline.getChildren() once per frame for the first '
                 f'{MOTION_LOAD_WATCH_MS // 1000} s after load and at every scroll sample: a tween outside those moments '
                 'is not seen',
                 'a requestAnimationFrame loop of the site itself is not seen; under reduced motion it shows only where it '
                 'hides a [data-reveal] element or moves a [data-parallax] element',
                 'the walk opens "/" alone')


def motion_mode() -> str:
    """OMNI_VISUAL_MOTION: off | warn. Any other value raises; never a silent default."""
    value = os.environ.get(MOTION_FLAG, 'warn').strip().lower()
    if value not in MOTION_MODES:
        raise ValueError(f'{MOTION_FLAG} must be one of {MOTION_MODES}, not {value!r}')
    return value


# Runs inside the sandbox; no argv. Free of omni_prod imports. It only measures: the checks are motion_evidence() below.
MOTION_SCRIPT = r'''
import json, os, subprocess, sys, time, urllib.parse, urllib.request
BUDGET, MAX_STEPS = %(budget)d, %(steps)d
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%%d" %% port
for _ in range(60):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); break
    except Exception:
        time.sleep(0.5)
WATCH = r"""(ms) => { window.__omniGsapMax = 0;
  const t0 = performance.now();
  (function tick() {
    try { if (window.gsap && gsap.globalTimeline && gsap.globalTimeline.getChildren) {
      const n = gsap.globalTimeline.getChildren(true, true, false)
                    .filter(t => (t.targets ? t.targets() : []).some(x => x instanceof Element)).length;
      if (n > window.__omniGsapMax) window.__omniGsapMax = n; } } catch (e) {}
    if (performance.now() - t0 < ms) requestAnimationFrame(tick);
  })(); }"""
GSAP_SEEN = "() => window.gsap ? (window.__omniGsapMax || 0) : -1"
STATE = r"""(mobile) => {
  const eff = (el) => { let o = 1, gone = false;
    for (let a = el; a && a.nodeType === 1; a = a.parentElement) { const s = getComputedStyle(a); o *= parseFloat(s.opacity || '1'); if (s.display === 'none') gone = true; }
    return [Math.round(o * 1000) / 1000, getComputedStyle(el).visibility === 'hidden' ? 1 : 0, gone ? 1 : 0]; };
  const doc = document.documentElement, A = document.getAnimations();
  return {reveal: [...document.querySelectorAll('[data-reveal],[data-stagger] .cards>.card,[data-stagger] .svc-list>li,[data-stagger] .steps>li,[data-stagger] .price-group')].map(eff),
          parallax: [...document.querySelectorAll('[data-parallax]')].map(el => getComputedStyle(el).transform),
          sw: doc.scrollWidth, limit: mobile ? Math.min(innerWidth, screen.width) : innerWidth, y: Math.round(scrollY),
          max_y: Math.max(0, doc.scrollHeight - innerHeight), vh: innerHeight,
          anims: A.length, running: A.filter(a => a.playState === 'running').length,
          gsap: (window.gsap && gsap.globalTimeline && gsap.globalTimeline.getChildren)
                ? gsap.globalTimeline.getChildren(true, true, false)
                      .filter(t => (t.targets ? t.targets() : []).some(x => x instanceof Element)).length : -1};
}"""
NAMES = r"""() => [...document.querySelectorAll('[data-reveal],[data-stagger] .cards>.card,[data-stagger] .svc-list>li,[data-stagger] .steps>li,[data-stagger] .price-group')].map(el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '')
  + (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''))"""
INFO = r"""(mobile) => {
  const vis = (el) => { if (!el) return false; const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const imgs = [...document.images];
  const details = document.querySelector('header details');
  const toggle = document.querySelector('header button[aria-expanded], header [aria-controls]');
  let menu = 'none';
  if (details && vis(details.querySelector('summary'))) menu = details.classList.contains('menu--sheet') ? 'sheet' : 'disclosure';
  else if (vis(toggle)) menu = 'toggle';
  else if ([...document.querySelectorAll('header nav a[href]')].some(vis)) menu = 'inline';
  return {images: {total: imgs.length, loaded: imgs.filter(i => i.complete && i.naturalWidth > 0).length,
                   lazy: imgs.filter(i => i.loading === 'lazy').length},
          menu: menu,
          effects: {reveal: document.querySelectorAll('[data-reveal]').length, parallax: document.querySelectorAll('[data-parallax]').length,
                    gsap: !!window.gsap, scroll_trigger: !!window.ScrollTrigger, animations: document.getAnimations().length,
                    scripts: [...document.scripts].map(s => (s.getAttribute('src') || '').split('/').pop()).filter(Boolean).slice(0, 12)}};
}"""
# [opacity, visibility hidden, display none]: an element under display:none is not drawn at all (a closed menu, a tab
# not chosen) -- it is neither content left hidden by the motion nor content shown, and is counted apart
HIDDEN = lambda s: {i for i, (o, hid, gone) in enumerate(s["reveal"]) if not gone and (hid or o < 0.05)}
SHOWN = lambda s: {i for i, (o, hid, gone) in enumerate(s["reveal"]) if not gone and not hid and o >= 0.999}
GONE = lambda s: {i for i, (o, hid, gone) in enumerate(s["reveal"]) if gone}


def walk(page, mobile, deadline):
    w = {"complete": False, "steps": 0, "samples": 0, "h_overflow": [], "animations_max": 0, "running_max": 0,
         "parallax_moved": False, "hidden_max": 0, "gsap_tweens_max": -1, "url": "/"}
    page.add_init_script("(" + WATCH + ")(%(watch)d)")           # from the first frame of the document: a short tween shows too
    page.goto(base + "/", wait_until="load", timeout=15000)
    w["url"] = urllib.parse.urlparse(page.url).path or "/"        # the page really walked (after any redirect)
    s = page.evaluate(STATE, mobile)                          # the first frame after load: a running entrance shows here
    w["animations_at_load"], w["running_at_load"] = s["anims"], s["running"]
    page.wait_for_timeout(600)
    s0 = page.evaluate(STATE, mobile)
    w["gsap_tweens_max"] = max(w["gsap_tweens_max"], s["gsap"], s0["gsap"], page.evaluate(GSAP_SEEN))
    names = page.evaluate(NAMES)
    w["info"] = page.evaluate(INFO, mobile)
    w["reveal_elements"], w["parallax_elements"] = len(s0["reveal"]), len(s0["parallax"])
    w["hidden_before_scroll"] = len(HIDDEN(s0))
    w["scrollable"] = s0["max_y"] > 0                         # a page that fits the screen has nothing to reveal on scroll
    ever, back = set(), set()

    def take(first=False):
        s = page.evaluate(STATE, mobile)
        hidden = HIDDEN(s)
        back.update(i for i in SHOWN(s) if i in ever)
        ever.update(hidden)
        w["samples"] += 1
        w["hidden_max"] = max(w["hidden_max"], len(hidden))
        w["animations_max"] = max(w["animations_max"], s["anims"])
        w["running_max"] = max(w["running_max"], s["running"])
        w["gsap_tweens_max"] = max(w["gsap_tweens_max"], s["gsap"], page.evaluate(GSAP_SEEN))
        if s["parallax"] != s0["parallax"]:
            w["parallax_moved"] = True
        if s["sw"] > s["limit"] + 2 and len(w["h_overflow"]) < 5:
            w["h_overflow"].append({"y": s["y"], "page_width": s["sw"], "viewport": s["limit"]})
        if first:
            w["hidden_after_first_scroll"] = len(hidden)
        return s

    page.evaluate("() => window.scrollTo(0, Math.round(innerHeight * 0.6))")     # the visitor's first scroll
    page.wait_for_timeout(120)
    take(first=True)
    page.wait_for_timeout(480)
    s = take()
    while w["steps"] < MAX_STEPS and time.monotonic() < deadline and s["y"] < s["max_y"]:
        page.evaluate("(y) => window.scrollTo(0, y)", min(s["max_y"], s["y"] + int(s["vh"] * 0.75)))
        w["steps"] += 1
        page.wait_for_timeout(120)
        take()                                                # mid-animation: a sideways scroll while it moves shows here
        page.wait_for_timeout(330)
        s = take()
    if s["y"] < s["max_y"]:
        w["stopped"] = "the walk stopped at y %%d of %%d (%%s)" %% (s["y"], s["max_y"],
                                                               "deadline" if time.monotonic() >= deadline else "step limit")
        return w
    page.wait_for_timeout(1000)                               # the last entrance (0.6 s) ends
    end = take()
    w["still_hidden_at_end"] = [names[i] if i < len(names) else str(i) for i in range(len(end["reveal"]))
                                if i not in SHOWN(end) and i not in GONE(end)]
    w["display_none_at_end"] = len(GONE(end))
    w["hidden_then_revealed"] = len(back)
    w["complete"] = True
    return w


out = {"walks": {}, "error": None}
try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                              args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        deadline = time.monotonic() + BUDGET
        try:
            for key, (w_, h_, mobile, reduced) in (("desktop", (1440, 900, False, "no-preference")),
                                                   ("mobile", (390, 844, True, "no-preference")),
                                                   ("reduced", (1440, 900, False, "reduce"))):
                ctx = b.new_context(viewport={"width": w_, "height": h_}, is_mobile=mobile, has_touch=mobile,
                                    device_scale_factor=1, locale="he-IL", reduced_motion=reduced)
                try:
                    out["walks"][key] = walk(ctx.new_page(), mobile, deadline)
                except Exception as e:
                    out["walks"][key] = {"complete": False, "stopped": ("%%s: %%s" %% (type(e).__name__, e))[:300]}
                ctx.close()
        finally:
            b.close()
except Exception as e:
    out["error"] = ("%%s: %%s" %% (type(e).__name__, e))[:300]
srv.terminate()
print("OMNI_VISUAL_MOTION " + json.dumps(out, ensure_ascii=False))
''' % {'budget': MOTION_BUDGET_S, 'steps': MOTION_MAX_STEPS, 'watch': MOTION_LOAD_WATCH_MS}


def parse_motion(stdout: str) -> dict | None:
    report = None
    for line in str(stdout).splitlines():
        if line.startswith('OMNI_VISUAL_MOTION '):
            try:
                report = json.loads(line[len('OMNI_VISUAL_MOTION '):])
            except ValueError:
                report = None
    if not (isinstance(report, dict) and isinstance(report.get('walks'), dict)):
        return None
    return report


def _check(status: str, detail: str, **more) -> dict:
    return {'status': status, 'detail': detail, **more}


def motion_evidence(data: dict, marked=()) -> dict:
    """The five checks from what MOTION_SCRIPT measured. A walk that did not reach the end makes the checks that need it
    NOT_RUN, never PASS; a page with no element of a kind makes its check NOT_APPLICABLE. `marked`: the site's .html files
    that mark an element to reveal; when the walked page shows none although the site marks some, the reveal checks are
    NOT_RUN (the walk did not reach them), never NOT_APPLICABLE."""
    if data.get('error'):
        return {'status': 'NOT_RUN', 'mode': 'warn', 'reason': str(data['error'])[:300]}
    walks = data['walks']
    walked = sorted({str(w['url']) for w in walks.values() if isinstance(w, dict) and w.get('url')})   # as the browser reported them
    moving = {k: walks.get(k) or {'complete': False, 'stopped': 'not measured'} for k in ('desktop', 'mobile')}
    reduced = walks.get('reduced') or {'complete': False, 'stopped': 'not measured'}
    checks: dict[str, dict] = {}
    not_run = {k: w.get('stopped') or 'incomplete' for k, w in {**moving, 'reduced': reduced}.items() if not w.get('complete')}
    if any(k in not_run for k in moving):
        why = '; '.join(f'{k}: {v}' for k, v in not_run.items() if k in moving)
        for name in ('reveal', 'end_visible', 'parallax', 'no_h_scroll'):
            checks[name] = _check('NOT_RUN', why)
    else:
        reveal = {k: int(w.get('reveal_elements') or 0) for k, w in moving.items()}
        if not any(reveal.values()) and marked:
            why = (f"the walked page ({', '.join(walked) or 'none reported'}) shows no [data-reveal] element, but the site marks some in "
                   f"{', '.join(list(marked)[:6])}: the walk did not reach them")
            checks['reveal'] = _check('NOT_RUN', why)
            checks['end_visible'] = _check('NOT_RUN', why)
        elif not any(reveal.values()):
            checks['reveal'] = _check('NOT_APPLICABLE', 'no [data-reveal] element on the page')
            checks['end_visible'] = _check('NOT_APPLICABLE', 'no [data-reveal] element on the page')
        elif not any(w.get('scrollable', True) for w in moving.values()):
            checks['reveal'] = _check('NOT_APPLICABLE', 'the page fits the screen at both viewports: nothing scrolls into view')
            checks['end_visible'] = _check('PASS' if not any(w.get('still_hidden_at_end') for w in moving.values()) else 'FAIL',
                                           'a page that does not scroll: every [data-reveal] element is checked as it loads',
                                           still_hidden={k: list(w['still_hidden_at_end']) for k, w in moving.items()
                                                         if w.get('still_hidden_at_end')})
        else:
            missed = [k for k, w in moving.items() if reveal[k] and w.get('scrollable', True) and not w.get('hidden_then_revealed')]
            checks['reveal'] = _check('FAIL' if missed else 'PASS',
                                      (f'no element was hidden after the first scroll and then shown ({", ".join(missed)})'
                                       if missed else 'sections were hidden after the first scroll and shown as they came in'),
                                      **{k: {'elements': reveal[k], 'hidden_before_scroll': w.get('hidden_before_scroll'),
                                             'hidden_after_first_scroll': w.get('hidden_after_first_scroll'),
                                             'hidden_then_revealed': w.get('hidden_then_revealed')} for k, w in moving.items()})
            hidden = {k: list(w.get('still_hidden_at_end') or []) for k, w in moving.items()}
            stuck = {k: v for k, v in hidden.items() if v}
            checks['end_visible'] = _check('FAIL' if stuck else 'PASS',
                                           ('content left hidden after scrolling to the end: '
                                            + '; '.join(f'{k}: {", ".join(v[:8])}' for k, v in stuck.items()))
                                           if stuck else 'every [data-reveal] element is at opacity 1 at the end of the page',
                                           still_hidden=stuck)
        if not any(int(w.get('parallax_elements') or 0) for w in moving.values()):
            checks['parallax'] = _check('NOT_APPLICABLE', 'no [data-parallax] element on the page')
        else:
            still = [k for k, w in moving.items() if int(w.get('parallax_elements') or 0) and not w.get('parallax_moved')]
            checks['parallax'] = _check('FAIL' if still else 'PASS',
                                        f'the parallax transform did not change on scroll ({", ".join(still)})' if still
                                        else 'the parallax transform changed on scroll')
        over = {k: w.get('h_overflow') for k, w in moving.items() if w.get('h_overflow')}
        checks['no_h_scroll'] = _check('FAIL' if over else 'PASS',
                                       'the page scrolled sideways while it moved' if over
                                       else 'no sideways scroll at any sample of either walk', samples=over)
    if 'reduced' in not_run:
        checks['reduced_motion'] = _check('NOT_RUN', f"reduced: {not_run['reduced']}")
    else:
        found = {'animations': max(int(reduced.get('animations_max') or 0), int(reduced.get('animations_at_load') or 0)),
                 'running': max(int(reduced.get('running_max') or 0), int(reduced.get('running_at_load') or 0)),
                 'hidden': int(reduced.get('hidden_max') or 0),
                 'still_hidden_at_end': len(reduced.get('still_hidden_at_end') or []),
                 'parallax_moved': bool(reduced.get('parallax_moved'))}
        if int(reduced.get('gsap_tweens_max', -1)) >= 0:        # gsap on the page: its timeline must stay empty
            found['gsap_tweens'] = int(reduced['gsap_tweens_max'])
        bad = [k for k, v in found.items() if v]
        checks['reduced_motion'] = _check('FAIL' if bad else 'PASS',
                                          f'with reduced motion the page still moved: {", ".join(bad)}' if bad
                                          else 'with reduced motion nothing animates and nothing is hidden', **found)
    states = [c['status'] for c in checks.values()]
    status = ('WARN' if 'FAIL' in states else 'NOT_RUN' if 'NOT_RUN' in states
              else 'PASS' if 'PASS' in states else 'NOT_APPLICABLE')
    content_hidden = (checks.get('end_visible') or {}).get('still_hidden') or {}
    alerts = []
    if content_hidden:
        alerts.append(checks['end_visible']['detail'])
    alerts += [f'{k}: {c["detail"]}' for k, c in checks.items() if c['status'] == 'FAIL' and k != 'end_visible']
    alerts += [f'{k}: NOT_RUN ({c["detail"]})' for k, c in checks.items() if c['status'] == 'NOT_RUN']
    counts = {k: w.get('info') for k, w in walks.items() if isinstance(w, dict) and w.get('info')}
    return {'status': status, 'mode': 'warn', 'walked': walked, 'content_hidden': content_hidden, 'alerts': alerts[:8],
            'checks': checks, 'counts': counts, 'limits': MOTION_LIMITS,
            'walks': {k: {f: w.get(f) for f in ('complete', 'stopped', 'steps', 'samples')}
                      for k, w in walks.items() if isinstance(w, dict)}}


MOTION_MARKERS = ('data-reveal', 'data-parallax', 'assets/motion.js')
# The motion pass starts only when at least motion_min_seconds_left() is left before the build's hard stop
# (BuildControl.time_left): the longest the call can take -- the transport timeout of the sandbox client that is actually
# used (RemoteSandboxConfig.timeout_seconds, 240 s by default; the sandbox itself stops a browser run at 150 s, but a
# sandbox that accepts the request and never answers holds the client for the whole transport timeout) -- plus this margin,
# so a hung sandbox leaves at least the margin before the stop. The 90 s is a margin chosen here, not a measured cost of
# what follows the pass (the gates, the commit and the billing).
MOTION_MARGIN_S = 90


def motion_transport_seconds(run) -> float:
    """The transport timeout of the sandbox client whose `_run` is `run`; the client's own default when it has no config."""
    from dataclasses import fields
    from .remote_sandbox import RemoteSandboxConfig
    config = getattr(getattr(run, '__self__', None), 'config', None)
    value = getattr(config, 'timeout_seconds', None)
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return float(next(f.default for f in fields(RemoteSandboxConfig) if f.name == 'timeout_seconds'))


def motion_min_seconds_left(run) -> float:
    return motion_transport_seconds(run) + MOTION_MARGIN_S


def site_has_motion(repository) -> bool:
    """The site carries scroll motion: a page of it marks an element to reveal or to move, or names the section library's
    motion.js. Only such a site costs the extra browser run; for any other product the evidence says why none ran."""
    return any(isinstance(text, str) and path.endswith('.html') and any(m in text for m in MOTION_MARKERS)
               for path, text in dict(repository or {}).items())


def motion_not_run(reason: str) -> dict:
    return {'status': 'NOT_RUN', 'mode': 'warn', 'reason': reason}


def motion_pending() -> dict:
    """What a verification round records: the motion pass never runs inside a round. It runs once, after the whole
    verification passed on the version that is kept (final_motion), and replaces this with its evidence."""
    return motion_not_run('the motion pass runs once, after the whole verification passed on the version that is kept; '
                          'it has not run for this round')


def final_motion(chain, repository, time_left) -> dict:
    """The motion pass on the chain's visual check (build_control.ControlledExecutor.motion_once calls it, once)."""
    from .behavior_acceptance import find_in_chain
    visual = find_in_chain(chain, VisualQAExecutor)
    if visual is None:
        return motion_not_run('the verification chain has no visual check')
    return visual._motion(repository, time_left)


def motion_after_verification(executor, repository, passed: bool) -> dict:
    """visual_qa.motion of a build or a modification: called once by each worker path after its engine returned, with
    the version it keeps. Warn mode: whatever happens here is recorded (in the visual check's last_visual['motion'] and
    returned) and nothing else; it never fails the build. A stop order (a cancel, the hard stop, the queue's timeout, the
    attempt ledger) still stops it, as at every other sandbox run (T4)."""
    from .behavior_acceptance import find_in_chain
    from .build_control import ControlledExecutor
    try:
        controlled = find_in_chain(executor, ControlledExecutor)
        if motion_mode() == 'off':
            evidence = {'status': 'OFF', 'mode': 'off', 'reason': f'{MOTION_FLAG}=off'}
        elif not passed:
            evidence = motion_not_run('the version that is kept did not pass the verification: the motion pass runs '
                                      'only on one that did')
        elif controlled is None:
            evidence = motion_not_run("no build control around the verification: the build's time limit is not known "
                                      "here, and the motion pass is not started without it")
        else:
            evidence = controlled.motion_once(repository)
    except Exception as exc:
        from .verification_verdict import reraise_control
        reraise_control(exc)
        evidence = motion_not_run(f'{type(exc).__name__}: {exc}'[:200])
    if evidence.get('status') == 'NOT_RUN':
        log.warning('visual_qa.motion NOT_RUN: %s', evidence.get('reason'))
    visual = find_in_chain(executor, VisualQAExecutor)
    if visual is not None and isinstance(visual.last_visual, dict):
        visual.last_visual['motion'] = evidence
    return evidence


def motion_not_saved(executor, why: str) -> dict:
    """N-a, N-e: a build whose gate failed (or that kept no releasable version: a rights-gate build commits one, a founder
    draft too, and neither is released) runs no motion pass; say why in the evidence in place of
    the round's "has not run for this round" text, as the modification path does."""
    from .behavior_acceptance import find_in_chain
    evidence = motion_not_run(f'the build has no releasable version ({why}): the motion pass runs only on a version that '
                              'is saved and released')
    visual = find_in_chain(executor, VisualQAExecutor)
    if visual is not None and isinstance(visual.last_visual, dict):
        visual.last_visual['motion'] = evidence
    return evidence


def motion_after_saved_version(executor, repository, passed: bool) -> dict:
    """motion_after_verification for a version that is already saved (the build after workspace.commit, the modification
    after propose() kept it for review). Warn mode is evidence only and never changes the outcome relative to main (B-1): a
    stop order or the hard stop that arrives only now, during the motion pass, cannot un-save the version, so it is recorded
    as motion NOT_RUN and the build finishes READY (billing settled), the modification READY_FOR_REVIEW. Only these two are
    caught, and only here; every other control exception (attempt ledger, queue timeout, model policy) still propagates."""
    from .build_control import BuildCancelled, BuildDeadline
    try:
        return motion_after_verification(executor, repository, passed)
    except (BuildCancelled, BuildDeadline) as exc:
        if isinstance(exc, BuildCancelled):
            reason = 'stop order arrived after the version was saved; motion pass skipped'
        else:
            reason = 'build time ran out after the version was saved; motion pass skipped'
        evidence = motion_not_run(reason)
        log.warning('visual_qa.motion NOT_RUN: %s', reason)
        from .behavior_acceptance import find_in_chain
        visual = find_in_chain(executor, VisualQAExecutor)
        if visual is not None and isinstance(visual.last_visual, dict):
            visual.last_visual['motion'] = evidence
        return evidence


def reveal_pages(repository) -> list[str]:
    """The site's .html files that mark an element to reveal (N-1: the walk opens "/" alone)."""
    return sorted(path for path, text in dict(repository or {}).items()
                  if isinstance(text, str) and path.endswith('.html') and 'data-reveal' in text)


def motion_pass(repository, run) -> dict:
    """One browser run of MOTION_SCRIPT and its evidence. Never raises for a failed run (a cancel, a deadline or a budget
    stop still ends the build); a run that measured nothing is NOT_RUN with its reason."""
    from .verification_verdict import reraise_control
    try:
        staged, argv = staged_script(repository, 'visual_motion', MOTION_SCRIPT)
        result = run(staged, argv, 'visual-motion', profile=BROWSER_PROFILE)
    except Exception as exc:
        reraise_control(exc)
        return motion_not_run(f'{type(exc).__name__}: {exc}'[:200])
    data = parse_motion(result.get('stdout', ''))
    if data is None:
        return {'status': 'NOT_RUN', 'mode': 'warn', 'reason': 'no motion report',
                'tail': (str(result.get('stdout', '')) + str(result.get('stderr', '')))[-300:]}
    evidence = motion_evidence(data, marked=reveal_pages(repository))
    if evidence['status'] != 'PASS':
        log.warning('visual_qa.motion %s: %s', evidence['status'], '; '.join(evidence.get('alerts') or [evidence.get('reason', '')]))
    return evidence


def parse(stdout: str) -> tuple[dict | None, bytes | None]:
    report, shot = None, None
    for line in str(stdout).splitlines():
        if line.startswith('OMNI_VISUAL_QA '):
            try:
                report = json.loads(line[len('OMNI_VISUAL_QA '):])
            except ValueError:
                report = None
        elif line.startswith('OMNI_VISUAL_SHOT '):
            try:
                shot = base64.b64decode(line[len('OMNI_VISUAL_SHOT '):], validate=True)
            except (ValueError, base64.binascii.Error):
                shot = None
    return report, shot


# Enforced by default: layout rules with 0 findings on the 5 working stored
# products x 2 viewports (verify-replay 38082307056) -- no false positives.
# Contrast/labels found real WCAG defects in 3 of 5 working products; they stay
# advisory until the founder decides the cost/quality trade-off.
DEFAULT_ENFORCED = ('no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'broken_image')


def enforced_rules() -> set[str]:
    raw = os.getenv('OMNI_VISUAL_QA_ENFORCE')
    if raw is None:
        return set(DEFAULT_ENFORCED)
    return {r.strip() for r in raw.split(',') if r.strip() in RULES}


class VisualQAExecutor:
    """Runs after the inner chain passed. Records per-viewport findings and
    screenshots (`last_visual`; screenshots go to `screenshot_sink(viewport,
    jpeg_bytes) -> key` when set). Blocks only on rules listed in
    OMNI_VISUAL_QA_ENFORCE (shadow mode otherwise)."""

    def __init__(self, inner, *, enabled: bool = True):
        self._inner = inner
        self._enabled = enabled
        self.screenshot_sink = None
        self.design_critic = None          # design_review.DesignCritic, installed per build (2026-11-09)
        self.extra_enforce = frozenset()   # rules one build blocks on besides the host's (site_content/full_page.py)
        self.full_page_review = True       # False on a game: OMNI_REVIEW_FULL_PAGE is for a site's pages, a game has one canvas
        self.last_shots = None             # {viewport: screenshot bytes} of the last check (G-APPLE's reviewers read them)
        self.last_full_shots = None        # OMNI_REVIEW_FULL_PAGE=on: every page whole, [{'page', 'viewport', 'image', 'cut'}]
        self.last_shots_repository = None  # ((path, sha256), ...) of what those pictures are of (brief_judge.web_files)
        self.last_visual: dict | None = None
        self.visual_rounds: list[dict] = []

    def _whole_site(self, repository, run):
        """The whole-page pictures for the reviewers; None, with no browser run, on a game (a site's review)."""
        if not self.full_page_review:
            return None
        full, self.last_visual['full_page'] = full_page_shots(repository, run)
        return full

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def _motion(self, repository, time_left) -> dict:
        """visual_qa.motion of the version that passed (evidence only): the one bounded browser run, or why none ran."""
        if motion_mode() == 'off':
            return {'status': 'OFF', 'mode': 'off', 'reason': f'{MOTION_FLAG}=off'}
        if not site_has_motion(repository):
            return {'status': 'NOT_APPLICABLE', 'mode': 'warn',
                    'reason': 'no .html page of the site marks an element to reveal or move, and none names motion.js'}
        if not self._enabled:
            return motion_not_run('the visual check is off on this host')
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            return motion_not_run('no sandbox runner')
        if not callable(time_left):          # B-1: an unknown time limit is not an unlimited one
            return motion_not_run("the build's time limit is not known here: the motion pass is not started without it")
        try:
            left = float(time_left())
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)
            return motion_not_run(f"the build's time limit could not be read ({type(exc).__name__}): not started")
        needed = motion_min_seconds_left(run)
        if left < needed:
            return motion_not_run(f"{int(left)} s remain before the build's hard stop, less than {int(needed)} s (the sandbox "
                                  f"transport timeout plus {MOTION_MARGIN_S} s): the motion pass was not started")
        try:
            return motion_pass(repository, run)
        except Exception as exc:          # the evidence never decides a build by crashing
            from .verification_verdict import reraise_control
            reraise_control(exc)
            return motion_not_run(f'{type(exc).__name__}: {exc}'[:200])

    def check(self, *, repository, spec, report):
        """This stage's own check on a report in which everything before it passed (VerificationGroup runs it
        directly; execute() keeps the standalone short-circuit)."""
        if not self._enabled:
            return report
        from .verification_verdict import no_checks, reraise_control, unverified
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            self.last_visual = {'status': 'NOT_RUN', 'reason': 'no sandbox runner'}
            return unverified(VISUAL_FAILURE_ID, 'no sandbox runner', report.build_log)        # T4: never a pass
        viewports, status, shots = {}, 'PASS', {}
        enforce = enforced_rules() | self.extra_enforce
        for name in VIEWPORTS:
            try:
                staged, argv = staged_script(repository, 'visual_qa', SCRIPT, name)
                result = run(staged, argv, f'visual-{name}', profile=BROWSER_PROFILE)
            except Exception as exc:
                reraise_control(exc)                   # T4: cancel / ledger / budget stop the build
                viewports[name] = {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {exc}'[:200]}
                status = 'NOT_RUN'
                continue
            data, shot = parse(result.get('stdout', ''))
            if data is not None and not (isinstance(data, dict) and isinstance(data.get('findings'), list)):
                viewports[name] = {'status': 'NOT_RUN', 'reason': 'malformed visual report'}   # T4: schema first
                status = 'NOT_RUN'
                continue
            if data is not None and int(result.get('returncode', 0) or 0) != 0:
                viewports[name] = {'status': 'NOT_RUN', 'reason': f"visual QA exited {result.get('returncode')}"}
                status = 'NOT_RUN'
                continue
            if data is None:
                viewports[name] = {'status': 'NOT_RUN', 'reason': 'no visual report',
                                   'tail': (str(result.get('stdout', '')) + str(result.get('stderr', '')))[-300:]}
                status = 'NOT_RUN'
                continue
            scan = data.get('float_scan')
            if scan is not None and not isinstance(scan, dict):
                scan = {'status': 'NOT_RUN', 'reason': 'malformed float_scan'}
            if scan is not None and scan.get('status') != 'OK':
                log.warning('visual_qa.float_scan %s (%s): %s %s', scan.get('status'), name, scan.get('reason', ''),
                            json.dumps(scan.get('skipped') or scan.get('limits_hit') or '')[:200])
            if 'float_overlap' in enforce and (scan is None or scan.get('status') != 'OK'):
                # fail closed: an enforced rule that was not fully measured verified nothing (never a pass)
                why = (scan or {}).get('reason') or json.dumps((scan or {}).get('skipped') or (scan or {}).get('limits_hit') or 'no float_scan in the report')
                viewports[name] = {'status': 'NOT_RUN', 'reason': f'float_overlap was not fully measured: {why}'[:200]}
                status = 'NOT_RUN'
                continue
            entry = {'status': 'PASS' if not data['findings'] else 'FINDINGS', 'findings': data['findings'][:40],
                     'float_scan': scan,
                     'counts': _counts(data['findings']), 'controls': data.get('controls'),
                     'text_elements': data.get('text_elements'), 'screenshot_bytes': len(shot) if shot else 0}
            if shot:
                shots[name] = shot
            if shot and self.screenshot_sink is not None:
                try:
                    entry['screenshot_key'] = self.screenshot_sink(name, shot)
                except Exception as exc:  # evidence storage must not change the outcome
                    entry['screenshot_error'] = type(exc).__name__
            viewports[name] = entry
        self.last_shots = dict(shots)
        from .brief_judge import web_files
        self.last_shots_repository = web_files(repository)
        self.last_full_shots = None
        blocking = [(v, f) for v, e in viewports.items() for f in e.get('findings', []) if f['kind'] in enforce]
        if status == 'NOT_RUN' and not blocking:       # T4: a viewport that was not inspected verified nothing
            self.last_visual = {'status': 'NOT_RUN', 'mode': 'enforce' if enforce else 'shadow', 'viewports': viewports}
            self.last_visual['motion'] = motion_pending()
            self.visual_rounds.append({'status': 'NOT_RUN', 'counts': {}})
            why = '; '.join(f"{v}: {e.get('reason')}" for v, e in viewports.items() if e.get('status') == 'NOT_RUN')
            return unverified(VISUAL_FAILURE_ID, why, report.build_log)
        inspected = sum(int(e.get('controls') or 0) + int(e.get('text_elements') or 0) for e in viewports.values())
        if not blocking and inspected == 0 and not any(e.get('findings') for e in viewports.values()):
            self.last_visual = {'status': 'NO_CHECKS', 'mode': 'enforce' if enforce else 'shadow', 'viewports': viewports}
            self.last_visual['motion'] = motion_pending()
            self.visual_rounds.append({'status': 'NO_CHECKS', 'counts': {}})
            return no_checks(VISUAL_FAILURE_ID, 'no control and no text element was inspected', report.build_log)
        if status == 'PASS' and any(e.get('findings') for e in viewports.values()):
            status = 'FINDINGS'
        self.last_visual = {'status': 'FAIL' if blocking else status, 'mode': 'enforce' if enforce else 'shadow',
                            'enforced_rules': sorted(enforce), 'viewports': viewports}
        self.last_visual['motion'] = motion_pending()
        self.visual_rounds.append({'status': self.last_visual['status'],
                                   'counts': {v: e.get('counts', {}) for v, e in viewports.items()}})
        if not blocking:
            full = None
            if full_page_mode() == 'on':
                # the whole site for the reviewers, only on a round this check passed (every picture is a browser run)
                full = self._whole_site(repository, run)
                self.last_full_shots = full
            critic = self.design_critic
            if critic is not None:
                try:
                    review = critic.review(spec=spec, shots=shots, **({'full': full} if full else {}))
                    self.last_visual['design_review'] = review
                    polish = critic.failures(review)
                except Exception as exc:          # the critic never decides a build by crashing
                    self.last_visual['design_review'] = {'status': 'NOT_RUN', 'reason': type(exc).__name__}
                    polish = ()
                if polish:
                    return ExecutionReport(False, polish, report.build_log)
            return report
        failures = tuple(AcceptanceFailure(VISUAL_FAILURE_ID, f"visual ({v}) {f['kind']}: {f['at']} {f['detail']}".strip(),
                                           'Fix the layout so it works on desktop (1440x900) and mobile (390x844).')
                         for v, f in blocking[:8])
        return ExecutionReport(False, failures, report.build_log)


def _counts(findings) -> dict:
    out: dict[str, int] = {}
    for f in findings:
        out[f['kind']] = out.get(f['kind'], 0) + 1
    return out
