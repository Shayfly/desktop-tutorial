"""RTL verification as a lead capability (warehouse 150, 2026-11-28): every component of a built Hebrew or Arabic page
is measured in a real Chromium, not read from its source.

The competitors break Hebrew and Arabic: the page is served left-to-right, the form fields are typed the wrong way, the
opening hours read "19:00-07:00", the arrows point backwards. A static scan sees none of that, because the defect is in
where the browser PUTS things. So the gate opens each page of the product in Chromium (phone and desktop), and measures:

  RTL_DOC_DIR         the page is mostly Hebrew or Arabic and the document is not right-to-left
  RTL_DOC_LANG        the document's language is missing or is not the language of the text (he / ar)
  RTL_BLOCK_LTR       a block of Hebrew or Arabic text is laid out left-to-right
  RTL_TEXT_ALIGN      a block of Hebrew or Arabic text is aligned to the physical left
  RTL_FIELD_DIR       a text field of the page is typed left-to-right
  RTL_FIELD_NOT_LTR   a phone, email, address or number field is typed right-to-left (it must stay left-to-right)
  RTL_LABEL_SIDE      a label is not at the start (right) side of its field
  RTL_TABLE_ORDER     the first column of a table is not the rightmost
  RTL_NAV_ORDER       the first link of a menu is not the rightmost
  RTL_LIST_SIDE       the bullets or numbers of a list are on the left
  RTL_NUMBER_REVERSED a time range, phone number, price list or number range reads backwards (the butcher page,
                      "07:00-19:00" shown as "19:00-07:00"): measured from where each character is drawn
  RTL_READING_ORDER   Hebrew, Latin and digit runs in one line are not in right-to-left reading order
  RTL_ICON_MIRROR     an arrow points the wrong way (a "->" in a Hebrew sentence, an unmirrored next/back icon)
  RTL_H_SCROLL        the page scrolls sideways at 320, 390, 768 or 1280 px
  RTL_CUT_OFF         part of an element is beyond the right edge, where a right-to-left page cannot scroll to
  RTL_PHYSICAL_CSS    margin/padding/border/inset/float/text-align written with left or right where a logical
                      property (inline-start, inline-end, start, end) exists; a rule scoped to [dir] is left alone

It extends the browser-check mechanism (visual_qa, runtime_load): a platform-owned script staged into the sandbox with
sandbox_script.staged_script and run in the sandbox's browser profile (browser_probe.BROWSER_PROFILE); the pages travel
as one JSON file of the snapshot; the executor wraps the chain like RuntimeLoadExecutor; the finding is written to the
build evidence ('rtl_verify') and read by release_policy. The gate is `RTL` (skill_units/gate: CALIBRATING, so it
WARNS until three builds have calibrated it; OMNI_GATE_RTL=off|warn|block switches it, any other value raises). A page
that is not mostly Hebrew or Arabic is NOT_APPLICABLE; a run that could not judge (no page, no sandbox runner, no
report) is NOT_RUN, said in the log and in the evidence, and in block mode it fails the build like any unverified check.

What this does NOT prove: that the words are good Hebrew (HE gate) or that an unnamed SVG arrow points the right way
(an icon is judged by its class or data-icon name, or by the arrow glyph in the text).
"""
from __future__ import annotations

import json
import logging

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .browser_probe import BROWSER_PROFILE
from .sandbox_script import SCRIPT_DIR, staged_script

GATE = 'RTL'
ACCEPTANCE_ID = 'gate-RTL-verify'
PAGES_PATH = f'{SCRIPT_DIR}/rtl_pages.json'
MAX_PAGES = 3
MAX_PAGE_CHARS = 300_000
MAX_FINDINGS_PER_PAGE = 40
MAX_FAILURES = 16                     # one failure per distinct code (there are 16): the repair sees every kind at once
SIZES = ((320, False), (390, True), (768, False), (1280, True))       # (width, the full component audit as well)
CODES = ('RTL_DOC_DIR', 'RTL_DOC_LANG', 'RTL_BLOCK_LTR', 'RTL_TEXT_ALIGN', 'RTL_FIELD_DIR', 'RTL_FIELD_NOT_LTR',
         'RTL_LABEL_SIDE', 'RTL_TABLE_ORDER', 'RTL_NAV_ORDER', 'RTL_LIST_SIDE', 'RTL_NUMBER_REVERSED',
         'RTL_READING_ORDER', 'RTL_ICON_MIRROR', 'RTL_H_SCROLL', 'RTL_CUT_OFF', 'RTL_PHYSICAL_CSS')
_LOG = logging.getLogger(__name__)

_FIX = {
    'RTL_DOC_DIR': 'Write <html lang="he" dir="rtl"> (lang="ar" for Arabic) so the whole page is laid out right-to-left.',
    'RTL_DOC_LANG': 'Set the language of <html> to the language of the text: lang="he" for Hebrew, lang="ar" for Arabic.',
    'RTL_BLOCK_LTR': 'Remove dir="ltr" / direction:ltr from the block; only a Latin-only fragment (a brand, a phone number) '
                     'may be left-to-right, and then only inside <bdi dir="ltr">.',
    'RTL_TEXT_ALIGN': 'Use text-align:start (the right side on a Hebrew or Arabic page), never text-align:left.',
    'RTL_FIELD_DIR': 'Let the field inherit the page direction (no dir="ltr", no direction:ltr) so a name or a message is typed '
                     'right-to-left.',
    'RTL_FIELD_NOT_LTR': 'Give phone, email, url and number fields dir="ltr" so what is typed stays in order; keep the label right-to-left.',
    'RTL_LABEL_SIDE': 'Put the label at the start (right) edge of its field: text-align:start for a label above the field, and '
                      'first in the row, on the right, for a label beside it or around a checkbox.',
    'RTL_TABLE_ORDER': 'Lay the table out right-to-left (no dir="ltr" on the table) so the first column is the rightmost.',
    'RTL_NAV_ORDER': 'Do not reverse the menu (flex-direction:row-reverse, float:left, dir="ltr"): the first link is the rightmost.',
    'RTL_LIST_SIDE': 'Use padding-inline-start for the list so the bullets are on the right.',
    'RTL_NUMBER_REVERSED': 'Wrap the time range, phone number or number range in <bdi dir="ltr">...</bdi> so it reads as written.',
    'RTL_READING_ORDER': 'Remove the override (unicode-bidi:bidi-override, direction:ltr) so Hebrew and Latin words follow right-to-left reading order.',
    'RTL_ICON_MIRROR': 'Use a left-pointing arrow for "next" (←, or mirror the icon with transform:scaleX(-1) in a right-to-left page).',
    'RTL_H_SCROLL': 'Make every element fit the width: no fixed width wider than the screen, wrap long text, no sideways scroll at 320 px.',
    'RTL_CUT_OFF': 'Keep the element inside the screen: part of it is beyond the right edge, where a right-to-left page cannot scroll.',
    'RTL_PHYSICAL_CSS': 'Replace left/right with the logical property (margin-inline-start, padding-inline-end, inset-inline-start, '
                        'float:inline-start, text-align:start) so the page mirrors by itself.',
}

# Runs in the page. opts = {full: bool}. Returns {applicable, script, findings: [{kind, at, detail}], checked: {...}}.
AUDIT_JS = r'''(opts) => {
  const F = [], seen = new Set(), checked = {text_nodes: 0, fields: 0, tables: 0, menus: 0, lists: 0, tokens: 0, icons: 0, rules: 0};
  const doc = document.documentElement, vw = doc.clientWidth;
  const RTLCH = /[֐-׿؀-ۿݐ-ݿיִ-﷿ﹰ-﻿]/;
  const HEB = /[֐-׿]/g, ARA = /[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]/g, LAT = /[A-Za-z]/g;
  const cs = (el) => getComputedStyle(el);
  const vis = (el) => { const s = cs(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0; };
  const where = (el) => { if (!el || !el.tagName) return '';
    const cls = el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/)[0] : '';
    const txt = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24);
    return el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (cls && cls !== '.' ? cls : '') + (txt ? ' "' + txt + '"' : ''); };
  const add = (kind, el, detail) => { const at = where(el), key = kind + '|' + at + '|' + detail;
    if (seen.has(key) || F.length >= 120) return; seen.add(key); F.push({kind, at, detail: String(detail).slice(0, 200)}); };
  const text = document.body ? document.body.innerText : '';
  const heb = (text.match(HEB) || []).length, ara = (text.match(ARA) || []).length, lat = (text.match(LAT) || []).length;
  const rtlLetters = heb + ara;
  const applicable = rtlLetters >= 10 && rtlLetters / (rtlLetters + lat) >= 0.5;
  const script = heb >= ara ? 'hebrew' : 'arabic';
  const out = (extra) => Object.assign({applicable, script, findings: F, checked}, extra || {});
  if (!applicable) return out();

  // ---- the page never scrolls sideways, and nothing hangs beyond the right edge (unreachable on a right-to-left page)
  if (doc.scrollWidth > vw + 1) {
    let worst = null, best = 0;
    for (const el of document.querySelectorAll('body *')) { const r = el.getBoundingClientRect();
      const beyond = Math.max(r.right - vw, -r.left); if (r.width && beyond > best) { best = beyond; worst = el; } }
    add('RTL_H_SCROLL', worst || doc, 'page width ' + doc.scrollWidth + 'px > screen ' + vw + 'px');
  }
  const clipped = (el) => { for (let a = el; a && a !== document.body && a !== doc; a = a.parentElement) { const s = cs(a);
    if (s.position === 'fixed') return true; if (a !== el && ['hidden', 'clip', 'auto', 'scroll'].includes(s.overflowX)) return true; } return false; };
  let cut = 0;
  for (const el of document.querySelectorAll('body *')) { if (cut >= 3) break;
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.right > vw + 2 && r.left < vw - 2 && vis(el) && !clipped(el)) { add('RTL_CUT_OFF', el, 'x ' + Math.round(r.left) + '..' + Math.round(r.right) + ' of ' + vw); cut++; } }
  if (!opts.full) return out();

  // ---- the document
  const dir = doc.getAttribute('dir');
  if (cs(doc).direction !== 'rtl') add('RTL_DOC_DIR', doc, 'the page is laid out ' + cs(doc).direction + (dir ? ' (dir="' + dir + '")' : ' (no dir on <html>)'));
  const lang = (doc.getAttribute('lang') || '').trim().toLowerCase();
  const share = (n) => n / (rtlLetters || 1);
  const langOk = (s) => s === 'hebrew' ? /^(he|iw)(-|$)/.test(lang) : /^ar(-|$)/.test(lang);
  const mixed = Math.min(heb, ara) / (rtlLetters || 1) > 0.2;
  if (!lang) add('RTL_DOC_LANG', doc, 'no lang on <html>');
  else if (!(mixed ? (langOk('hebrew') || langOk('arabic')) : langOk(script))) add('RTL_DOC_LANG', doc, 'lang="' + lang + '" on a ' + script + ' page');

  // ---- the text nodes of the visible page
  const visCache = new Map(), isVis = (el) => { if (!visCache.has(el)) visCache.set(el, vis(el)); return visCache.get(el); };
  const nodes = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n && nodes.length < 1500; n = walker.nextNode()) {
    const el = n.parentElement; if (!el || /^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT|OPTION)$/.test(el.tagName)) continue;
    if (!n.nodeValue.trim() || !isVis(el)) continue; nodes.push({n, el}); }
  checked.text_nodes = nodes.length;
  const topWhile = (el, test) => { let t = el; while (t.parentElement && t.parentElement !== document.body && t.parentElement !== doc && test(cs(t.parentElement))) t = t.parentElement; return t; };
  for (const {n, el} of nodes) {
    if (!RTLCH.test(n.nodeValue)) continue;
    const s = cs(el);
    if (s.direction !== 'rtl') add('RTL_BLOCK_LTR', topWhile(el, (p) => p.direction !== 'rtl'), 'text in ' + script + ' is laid out left-to-right');
    else if (s.textAlign === 'left') add('RTL_TEXT_ALIGN', topWhile(el, (p) => p.textAlign === 'left'), 'text-align:left on ' + script + ' text');
  }

  // ---- forms: fields, labels, placeholders
  const SKIP = /^(hidden|checkbox|radio|submit|button|image|file|range|color|reset)$/;
  const LTRTYPE = /^(tel|email|url|number)$/, LTRMODE = /^(tel|numeric|decimal|email|url)$/, LTRAUTO = /^(tel|email|url|cc-number|postal-code)/;
  const unionRect = (root, skipFields) => { let l = 1e9, r = -1e9, t = 1e9, b = -1e9, first = null;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) { if (!n.nodeValue.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n); const rc = rg.getBoundingClientRect(); if (!rc.width) continue;
      first = first || n; l = Math.min(l, rc.left); r = Math.max(r, rc.right); t = Math.min(t, rc.top); b = Math.max(b, rc.bottom); }
    return first ? {left: l, right: r, top: t, bottom: b, first} : null; };
  const fields = [...document.querySelectorAll('input, textarea, select')].filter((el) => !(el.tagName === 'INPUT' && el.type === 'hidden') && isVis(el));
  checked.fields = fields.length;
  for (const f of fields) {
    const type = (f.getAttribute('type') || 'text').toLowerCase(), s = cs(f);
    const ltrField = LTRTYPE.test(type) || LTRMODE.test((f.getAttribute('inputmode') || '').toLowerCase()) || LTRAUTO.test((f.getAttribute('autocomplete') || '').toLowerCase());
    const toggle = f.tagName === 'INPUT' && /^(checkbox|radio)$/.test(type);
    if (!toggle && !SKIP.test(type)) {
      if (ltrField) { if (s.direction !== 'ltr') add('RTL_FIELD_NOT_LTR', f, type + ' field typed right-to-left'); }
      else if (s.direction !== 'rtl') add('RTL_FIELD_DIR', f, 'a text field typed left-to-right' + (f.getAttribute('placeholder') ? ' (placeholder "' + f.getAttribute('placeholder').slice(0, 20) + '")' : ''));
      else if (s.textAlign === 'left') add('RTL_TEXT_ALIGN', f, 'text-align:left in a field');
    }
    const label = (f.labels && f.labels[0]) || null; if (!label || !isVis(label)) continue;
    const fr = f.getBoundingClientRect(), tr = unionRect(label);
    if (!tr || (!toggle && fr.width < 20)) continue;
    const sameRow = tr.bottom > fr.top + 1 && tr.top < fr.bottom - 1;
    if (sameRow) {
      const labelFirst = label.contains(f) ? !!(tr.first.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING) : !!(label.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING);
      const lc = (tr.left + tr.right) / 2, fc = (fr.left + fr.right) / 2;
      if (labelFirst ? !(lc > fc) : !(fc > lc)) add('RTL_LABEL_SIDE', label, 'the ' + (labelFirst ? 'label' : 'field') + ' should be on the right of the ' + (labelFirst ? 'field' : 'label'));
    } else if (tr.bottom <= fr.top + 2 && (fr.right - tr.right) > (tr.left - fr.left) + 2) {
      add('RTL_LABEL_SIDE', label, 'the label sits at the left edge of its field');
    }
  }

  // ---- tables
  for (const t of document.querySelectorAll('table')) { if (!isVis(t)) continue; checked.tables++;
    for (const row of [...t.rows].slice(0, 30)) { const cells = [...row.cells].filter(isVis); if (cells.length < 2) continue;
      const a = cells[0].getBoundingClientRect(), b = cells[1].getBoundingClientRect();
      if (Math.abs(a.top - b.top) < 6 && a.right < b.right - 1) { add('RTL_TABLE_ORDER', t, 'the first column is on the left'); break; } } }

  // ---- menus: the first link is the rightmost
  for (const nav of document.querySelectorAll('nav, [role=navigation], [role=menubar]')) { if (!isVis(nav)) continue;
    const links = [...nav.querySelectorAll('a[href], button')].filter(isVis); if (links.length < 2) continue;
    const top0 = links[0].getBoundingClientRect().top, row = links.filter((l) => Math.abs(l.getBoundingClientRect().top - top0) < 10);
    if (row.length < 2) continue; checked.menus++;
    const cx = row.map((l) => { const r = l.getBoundingClientRect(); return (r.left + r.right) / 2; });
    for (let i = 0; i + 1 < cx.length; i++) if (!(cx[i] > cx[i + 1] - 1)) { add('RTL_NAV_ORDER', nav, '"' + (row[i].textContent || '').trim().slice(0, 16) + '" is left of "' + (row[i + 1].textContent || '').trim().slice(0, 16) + '"'); break; } }

  // ---- lists: the bullets are on the right
  for (const l of document.querySelectorAll('ul, ol')) { if (!isVis(l)) continue; const s = cs(l), li = l.querySelector(':scope > li');
    if (!li || cs(li).display !== 'list-item' || s.listStyleType === 'none') continue; checked.lists++;
    if (parseFloat(s.paddingLeft) > parseFloat(s.paddingRight) + 1) add('RTL_LIST_SIDE', l, 'padding-left ' + s.paddingLeft + ' > padding-right ' + s.paddingRight); }

  // ---- numbers, times, phones: read from where each character is drawn
  const NUM = /\d[\d,.:]*(?:\s*[\-–—−\/]\s*\d[\d,.:]*|\s\d[\d,.:]*)+/g;
  const rectOf = (n, a, b) => { const r = document.createRange(); r.setStart(n, a); r.setEnd(n, b); const rs = r.getClientRects(); return rs.length ? rs[0] : null; };
  for (const {n, el} of nodes) { if (checked.tokens > 400) break;
    if (cs(el).direction !== 'rtl') continue;
    NUM.lastIndex = 0; let m; const v = n.nodeValue;
    while ((m = NUM.exec(v)) && checked.tokens <= 400) { checked.tokens++;
      const a = rectOf(n, m.index, m.index + 1), z = rectOf(n, m.index + m[0].length - 1, m.index + m[0].length);
      if (a && z && Math.abs(a.top - z.top) < a.height * 0.5 && a.left > z.left + 0.5) add('RTL_NUMBER_REVERSED', el, '"' + m[0].slice(0, 30) + '" reads backwards'); } }

  // ---- mixed Hebrew / Latin / digits: the runs of one line follow right-to-left reading order
  let mixedNodes = 0;
  for (const {n, el} of nodes) { if (mixedNodes > 300) break;
    const v = n.nodeValue; if (!RTLCH.test(v) || !/[A-Za-z0-9]/.test(v)) continue; mixedNodes++;
    const groups = []; let g = null; const W = /\S+/g; let m;
    while ((m = W.exec(v))) { const w = m[0], hasR = RTLCH.test(w), hasL = /[A-Za-z0-9]/.test(w);
      const cls = hasR && hasL ? 'M' : hasR ? 'R' : hasL ? 'L' : 'N';
      if (cls === 'N') continue;
      if (cls === 'M') { g = null; groups.push({cls: 'M'}); continue; }
      if (g && g.cls === cls) g.end = m.index + w.length; else { g = {cls, start: m.index, end: m.index + w.length}; groups.push(g); } }
    for (let i = 0; i + 1 < groups.length; i++) { const a = groups[i], b = groups[i + 1]; if (a.cls === 'M' || b.cls === 'M') continue;
      const ra = document.createRange(), rb = document.createRange(); ra.setStart(n, a.start); ra.setEnd(n, a.end); rb.setStart(n, b.start); rb.setEnd(n, b.end);
      if (ra.getClientRects().length !== 1 || rb.getClientRects().length !== 1) continue;
      const x = ra.getBoundingClientRect(), y = rb.getBoundingClientRect();
      if (Math.abs(x.top - y.top) > x.height * 0.6) continue;
      if (!((x.left + x.right) / 2 > (y.left + y.right) / 2 + 1)) { add('RTL_READING_ORDER', el, '"' + v.slice(a.start, a.end).slice(0, 14) + '" then "' + v.slice(b.start, b.end).slice(0, 14) + '" run left-to-right'); break; } } }

  // ---- icons and arrows that must mirror
  for (const {n, el} of nodes) { if (!RTLCH.test(n.nodeValue) && !RTLCH.test(el.parentElement ? el.parentElement.textContent : '')) continue;
    if (/[→➡▶⟶⇒⮕]/.test(n.nodeValue)) { checked.icons++; add('RTL_ICON_MIRROR', el, 'an arrow that points right in a right-to-left page'); } }
  const mirrored = (el) => { for (let a = el, i = 0; a && i < 4; a = a.parentElement, i++) { const t = cs(a).transform;
    const m = t && t !== 'none' ? t.match(/matrix\(([^,]+),/) : null; if (m && parseFloat(m[1]) < 0) return true; } return false; };
  for (const el of document.querySelectorAll('[class*=arrow i], [class*=chevron i], [class*=caret i], [data-icon]')) {
    if (!isVis(el)) continue; const name = ((typeof el.className === 'string' ? el.className : '') + ' ' + (el.getAttribute('data-icon') || '')).toLowerCase();
    if (!/(arrow|chevron|caret|next|prev|forward|back)/.test(name) || /(up|down|top|bottom)/.test(name)) continue; checked.icons++;
    if ((el.getAttribute('data-points') || '').toLowerCase() === 'left') continue;
    if (!mirrored(el)) add('RTL_ICON_MIRROR', el, 'the "' + name.trim().slice(0, 24) + '" icon is not mirrored'); }

  // ---- logical CSS: no physical left/right where a logical property exists
  const PHYS = {'margin-left': 'margin-inline-start', 'margin-right': 'margin-inline-end', 'padding-left': 'padding-inline-start', 'padding-right': 'padding-inline-end',
    'border-left': 'border-inline-start', 'border-right': 'border-inline-end', 'border-left-width': 'border-inline-start-width', 'border-right-width': 'border-inline-end-width',
    'border-left-color': 'border-inline-start-color', 'border-right-color': 'border-inline-end-color', 'border-left-style': 'border-inline-start-style', 'border-right-style': 'border-inline-end-style',
    'left': 'inset-inline-start', 'right': 'inset-inline-end', 'float': 'float:inline-start|inline-end', 'clear': 'clear:inline-start|inline-end', 'text-align': 'text-align:start|end'};
  const declared = (css) => { const o = {}; for (const part of css.split(';')) { const i = part.indexOf(':'); if (i > 0) o[part.slice(0, i).trim().toLowerCase()] = part.slice(i + 1).trim().toLowerCase(); } return o; };
  const physical = (css) => { const d = declared(css), bad = [];
    for (const [p, v] of Object.entries(d)) { if (!(p in PHYS)) continue;
      if ((p === 'float' || p === 'clear' || p === 'text-align') && !/^(left|right)$/.test(v)) continue;
      const mate = p.includes('left') ? p.replace('left', 'right') : p.includes('right') ? p.replace('right', 'left') : null;
      if (mate && d[mate] === v) continue;                                   // a symmetric pair (left:0; right:0) has no side
      bad.push(p + ': ' + v + ' (use ' + PHYS[p] + ')'); }
    return bad; };
  const walkRules = (rules) => { for (const r of rules) { checked.rules++;
    if (r.cssRules && !r.selectorText) { walkRules(r.cssRules); continue; }
    if (!r.selectorText || !r.style || /\[dir|:dir\(|:lang\(/.test(r.selectorText)) continue;
    const bad = physical(r.style.cssText); if (bad.length) add('RTL_PHYSICAL_CSS', null, r.selectorText.slice(0, 60) + ' { ' + bad[0] + ' }'); } };
  for (const sh of document.styleSheets) { try { walkRules(sh.cssRules); } catch (e) { /* a cross-origin sheet: not ours */ } }
  for (const el of document.querySelectorAll('[style]')) { const bad = physical(el.getAttribute('style') || ''); if (bad.length) add('RTL_PHYSICAL_CSS', el, 'style="' + bad[0] + '"'); }
  return out();
}'''

# Runs inside the sandbox (browser profile). Prints one line: "OMNI_RTL <json>". Free of omni_prod imports.
SCRIPT = r'''
import json, os, sys, time
pages = json.load(open(".omni/_sandbox/rtl_pages.json", encoding="utf-8"))
AUDIT = r"""__AUDIT__"""
SIZES = __SIZES__
MAX = __MAX__
out = {"pages": [], "errors": []}
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                          args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    ctx = b.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1, locale="he-IL")
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("data:", "about:")) else r.abort())
    for path, html in pages:
        entry = {"path": path, "applicable": False, "script": None, "findings": [], "checked": {}}
        try:
            page = ctx.new_page()
            page.on("pageerror", lambda e: out["errors"].append(("uncaught: " + str(e))[:160]))
            page.set_content(html, wait_until="load", timeout=15000)
            page.wait_for_timeout(250)
            merged = {}
            for width, full in SIZES:
                page.set_viewport_size({"width": width, "height": 800})
                page.wait_for_timeout(120)
                r = page.evaluate(AUDIT, {"full": full})
                entry["applicable"], entry["script"] = r["applicable"], r["script"]
                for k, v in r["checked"].items():
                    entry["checked"][k] = max(entry["checked"].get(k, 0), v)
                for f in r["findings"]:
                    key = (f["kind"], f["at"], f["detail"])
                    merged.setdefault(key, dict(f, viewports=[])) ["viewports"].append(width)
                if not r["applicable"]:
                    break
            entry["findings"] = list(merged.values())[:MAX]
            entry["finding_count"] = len(merged)
            page.close()
        except Exception as exc:
            entry["error"] = (type(exc).__name__ + ": " + str(exc))[:200]
        out["pages"].append(entry)
    b.close()
print("OMNI_RTL " + json.dumps(out, ensure_ascii=False))
'''.replace('__AUDIT__', AUDIT_JS).replace('__SIZES__', repr(list(SIZES))).replace('__MAX__', str(MAX_FINDINGS_PER_PAGE))


def parse(stdout: str) -> dict | None:
    for line in str(stdout).splitlines():
        if line.startswith('OMNI_RTL '):
            try:
                data = json.loads(line[len('OMNI_RTL '):])
            except ValueError:
                return None
            return data if isinstance(data, dict) and isinstance(data.get('pages'), list) else None
    return None


def judge(data: dict) -> dict:
    """The verdict of one parsed run: {'status', 'pages': [...], 'findings': [{page, kind, at, detail, viewports}]}.
    A page that errored is NOT_RUN for that page; any NOT_RUN page with nothing found makes the run NOT_RUN."""
    findings, not_run, applicable = [], [], 0
    for entry in data['pages']:
        if entry.get('error'):
            not_run.append(f"{entry.get('path')}: {entry['error']}")
            continue
        if entry.get('applicable'):
            applicable += 1
        for f in entry.get('findings') or ():
            if f.get('kind') not in CODES:
                raise ValueError(f"rtl_verify: the audit reported an undeclared code {f.get('kind')!r}")
            findings.append({'page': entry.get('path'), **f})
    if findings:
        status = 'fail'
    elif not_run:
        status = 'NOT_RUN'
    else:
        status = 'pass' if applicable else 'NOT_APPLICABLE'
    return {'status': status, 'findings': findings, 'not_run': not_run, 'pages': len(data['pages']), 'applicable_pages': applicable}


class CouldNotRun(Exception):
    """The measurement printed no report: NOT_RUN, never a pass."""


def measure(run, pages: list[tuple[str, str]], repository: dict | None = None) -> dict:
    """Stage the script and the pages into the snapshot, run it in the browser profile and judge what it printed.
    `run` is the sandbox's `_run(repository, argv, label, profile=...)`. Raises CouldNotRun when no report came back."""
    staged = dict(repository or {})
    staged[PAGES_PATH] = json.dumps(pages, ensure_ascii=False)
    staged, argv = staged_script(staged, 'rtl_verify', SCRIPT)
    result = run(staged, argv, 'rtl-verify', profile=BROWSER_PROFILE)
    data = parse(result.get('stdout', ''))
    if data is None or int(result.get('returncode', 0) or 0) != 0:
        raise CouldNotRun('the right-to-left run printed no report'
                          + (f" (exit {result.get('returncode')})" if result.get('returncode') else ''))
    return judge(data)


class RtlVerifyExecutor:
    """warn: the measurement is recorded and the build goes on. block: each distinct finding fails the build."""

    def __init__(self, inner, mode: str):
        self._inner, self.mode, self.last_rtl = inner, mode, None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report                      # a product that fails earlier checks is not measured
        return self.check(repository=repository, report=report)

    def _not_run(self, reason: str, report):
        self.last_rtl = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': reason[:300]}
        _LOG.warning('RTL_NOT_RUN mode=%s reason=%s', self.mode, reason[:300])
        if self.mode != 'block':
            return report
        from .verification_verdict import unverified      # NOT_RUN is not PASS
        return unverified(ACCEPTANCE_ID, reason, report.build_log)

    def _pages(self, repository) -> list[tuple[str, str]]:
        from .skill_units import gate as G
        rendered = getattr(self._inner, 'last_pages', None)
        found = G.served_copy(G.pages(repository), rendered if isinstance(rendered, dict) else None)
        return [(path, html) for path, html in found[:MAX_PAGES] if len(html) <= MAX_PAGE_CHARS]

    def check(self, *, repository, report):
        pages = self._pages(repository)
        if not pages:
            return self._not_run('no HTML page (within the size limit) in the generated repository', report)
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            return self._not_run('no sandbox runner', report)
        try:
            verdict = measure(run, pages, repository)
        except CouldNotRun as exc:
            return self._not_run(str(exc), report)
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)               # a cancel, a deadline or a budget stop ends the build; it is not a result
            return self._not_run(f'the right-to-left run could not start: {type(exc).__name__}: {exc}', report)
        self.last_rtl = {**verdict, 'mode': self.mode, 'findings': verdict['findings'][:MAX_FINDINGS_PER_PAGE]}
        _LOG.info('RTL_VERIFY mode=%s status=%s findings=%d', self.mode, verdict['status'], len(verdict['findings']))
        if verdict['status'] == 'NOT_RUN':
            return self._not_run('; '.join(verdict['not_run']), report)
        if verdict['status'] != 'fail' or self.mode != 'block':
            return report
        first = {}
        for f in verdict['findings']:
            first.setdefault(f['kind'], f)
        failures = tuple(AcceptanceFailure(ACCEPTANCE_ID, f"{kind}: {f['detail']} ({f['at']}). {_FIX[kind]}")
                         for kind, f in list(first.items())[:MAX_FAILURES])
        return ExecutionReport(False, tuple(report.failures) + failures, report.build_log)


def install(engine) -> str:
    """Install the RTL gate in its gate mode (said in the log and written to gate_modes on every build). Returns the mode."""
    from .skill_units import gate as G
    core = getattr(engine, 'core', engine)
    mode = G.mode(GATE)
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = mode
    core.gate_modes = modes
    if mode == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this build is NOT checked by %s', GATE, GATE, GATE)
        return mode
    _LOG.info('GATE_ON gate=%s mode=%s', GATE, mode)
    core.executor = core.rtl_verify_check = RtlVerifyExecutor(core.executor, mode)
    return mode


def report(engine) -> dict:
    core = getattr(engine, 'core', engine)
    modes = getattr(core, 'gate_modes', None)
    checker = getattr(core, 'rtl_verify_check', None)
    return {'gate': GATE, 'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'last': checker.last_rtl if isinstance(checker, RtlVerifyExecutor) else None}
