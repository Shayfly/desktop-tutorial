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
  RTL_ICON_MIRROR     an arrow of known meaning points the wrong way: "next" points right, "back" points left
  RTL_H_SCROLL        the page scrolls sideways at 320, 375, 390, 768 or 1280 px
  RTL_CUT_OFF         part of an element is beyond the right edge, where a right-to-left page cannot scroll to
  RTL_LATIN_TOKEN     a Latin token with @, a dot or a slash (a handle, an email, a URL) is not isolated: "@maya.gelato" is
                      drawn "maya.gelato@" (production 2026-11-30, bld_28fdcdc4); it must sit in <bdi dir="ltr"> or an
                      element with dir="ltr"
  RTL_PHYSICAL_CSS    margin/padding/border/inset/float/text-align written with left or right where a logical
                      property (inline-start, inline-end, start, end) exists; a rule scoped to [dir] is left alone

It extends the browser-check mechanism (visual_qa, runtime_load): a platform-owned script staged into the sandbox with
sandbox_script.staged_script and run in the sandbox's browser profile (browser_probe.BROWSER_PROFILE). It judges what
the CUSTOMER SEES (review of #580, 2026-11-28): the script starts the product the way the preview does (.omni/project.json
`start`, as visual_qa and game_runtime do) and opens the SERVED page with page.goto, so a linked stylesheet or script
loads like it does in the customer's browser. Pages: the home page "/" first, then the same-origin pages it links to, at
most MAX_PAGES (OMNI_RTL_MAX_PAGES overrides, the tests raise it); every page that was not measured is named, with its
reason, in the log and in the evidence ('skipped'). Requests to any other host (fonts, CDNs) are blocked and counted
('blocked_external'): the sandbox has no network, a hung request would only cost the page its load timeout, and the page
is measured with the fallback fonts. If the product cannot be served, or a local stylesheet or script of a page does not
load (HTTP error or failed request), that page is NOT judged: the run is NOT_RUN with the reason -- never a pass and
never NOT_APPLICABLE. The finding is written to the build evidence ('rtl_verify') and read by release_policy. The gate is
`RTL` (skill_units/gate: CALIBRATING, so it WARNS until three builds have calibrated it;
OMNI_GATE_RTL=off|warn|block switches it, any other value raises). A page that is not mostly Hebrew or Arabic is
NOT_APPLICABLE; a run that could not judge (no manifest, no sandbox runner, no report, a page that did not load) is
NOT_RUN, said in the log and in the evidence, and in block mode it fails the build like any unverified check.

Cost: before any browser starts, `may_be_rtl` reads the repository's files; when no file has ten Hebrew or Arabic
letters and none says dir="rtl", direction:rtl or lang="he"/"ar", the result is NOT_APPLICABLE without a browser
('browser_started': false in the evidence). In every other case (some file has Hebrew or Arabic text or a direction marker)
ONE Chromium and one server start per passing round of the build, with the pages above at 320, 375, 390, 768 and 1280 px.

What this does NOT prove: that the words are good Hebrew (HE gate); that an arrow with no known meaning points the right way
(an arrow is judged only when its meaning -- next or back, from its class, aria-label or the words around it -- and its
direction -- left or right, from its glyph or its class, after any mirroring -- are both known; every other arrow is
counted in 'icons_unjudged', never passed); that a range written with spaces around a dash between plain numbers
("12 - 45") reads right (it may be two different numbers; a time range with spaces and an unspaced range are judged); or
anything on a page that is not linked from the home page.
"""
from __future__ import annotations

import json
import logging
import os
import re

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .browser_probe import BROWSER_PROFILE
from .sandbox_script import SCRIPT_DIR, staged_script

GATE = 'RTL'
ACCEPTANCE_ID = 'gate-RTL-verify'
PAGES_PATH = f'{SCRIPT_DIR}/rtl_pages.json'
MAX_PAGES = 3                         # the home page and the pages it links to; OMNI_RTL_MAX_PAGES overrides (tests)
MAX_FINDINGS_PER_PAGE = 40            # per page: the script keeps this many of each page's findings and counts the rest
MAX_FAILURES = 17                     # one failure per distinct code (there are 17): the repair sees every kind at once
SIZES = ((320, False), (375, False), (390, True), (768, False), (1280, True))       # (width, the full component audit as well)
CODES = ('RTL_DOC_DIR', 'RTL_DOC_LANG', 'RTL_BLOCK_LTR', 'RTL_TEXT_ALIGN', 'RTL_FIELD_DIR', 'RTL_FIELD_NOT_LTR',
         'RTL_LABEL_SIDE', 'RTL_TABLE_ORDER', 'RTL_NAV_ORDER', 'RTL_LIST_SIDE', 'RTL_NUMBER_REVERSED',
         'RTL_READING_ORDER', 'RTL_LATIN_TOKEN', 'RTL_ICON_MIRROR', 'RTL_H_SCROLL', 'RTL_CUT_OFF', 'RTL_PHYSICAL_CSS')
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
    'RTL_LATIN_TOKEN': 'Wrap every handle, email address and URL in <bdi dir="ltr">...</bdi> (for example <bdi dir="ltr">@maya.gelato</bdi>) '
                       'so it reads as written; without it the "@" is drawn at the wrong end.',
    'RTL_ICON_MIRROR': 'In a right-to-left page "next" points left and "back" points right: swap the glyph or mirror the icon '
                       '(transform:scaleX(-1)) for the one named. An arrow that already points that way is correct: leave it as it is.',
    'RTL_H_SCROLL': 'Make every element fit the width: no fixed width wider than the screen, wrap long text, no sideways scroll at 320 px.',
    'RTL_CUT_OFF': 'Keep the element inside the screen: part of it is beyond the right edge, where a right-to-left page cannot scroll.',
    'RTL_PHYSICAL_CSS': 'Replace left/right with the logical property (margin-inline-start, padding-inline-end, inset-inline-start, '
                        'float:inline-start, text-align:start) so the page mirrors by itself. Centring with left:50% and '
                        'transform:translateX(-50%) is already correct: leave it.',
}

# Runs in the page. opts = {full: bool}. Returns {applicable, script, findings: [{kind, at, detail}], checked: {...}}.
AUDIT_JS = r'''(opts) => {
  const F = [], seen = new Set(), checked = {text_nodes: 0, fields: 0, tables: 0, menus: 0, lists: 0, tokens: 0, latin_tokens: 0, icons: 0, icons_unjudged: 0, rules: 0};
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
  const SKIP = /^(hidden|checkbox|radio|submit|button|image|file|range|color|reset|password)$/;     // a password has no side: it is typed either way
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

  // ---- numbers, times, phones: read from where each character is drawn. A match starts and ends on a DIGIT (a trailing
  // comma, full stop or colon is punctuation of the sentence, drawn on the other side of the number by design), and the
  // digits are Latin, Arabic-Indic or Persian. A range is a join WITHOUT spaces ("07:00–19:00", "03-1234567", "30/40")
  // or digit groups ("052 731 4489"); a dash WITH spaces is judged only between two times ("07:00 – 19:00"): "12 – 45"
  // may be two different numbers (an age, then a price) and is not judged.
  const DG = '0-9٠-٩۰-۹', NUMB = '[' + DG + '](?:[' + DG + ',.:]*[' + DG + '])?';
  const NUMS = [new RegExp(NUMB + '(?:[-–—−/]' + NUMB + '|\\s+' + NUMB + ')+', 'g'),
                new RegExp('[0-9]{1,2}:[0-9]{2}\\s+[-–—−]\\s+[0-9]{1,2}:[0-9]{2}', 'g')];
  const rectOf = (n, a, b) => { const r = document.createRange(); r.setStart(n, a); r.setEnd(n, b); const rs = r.getClientRects(); return rs.length ? rs[0] : null; };
  for (const {n, el} of nodes) { if (checked.tokens > 400) break;
    if (cs(el).direction !== 'rtl') continue;
    for (const NUM of NUMS) {
      NUM.lastIndex = 0; let m; const v = n.nodeValue;
      while ((m = NUM.exec(v)) && checked.tokens <= 400) { checked.tokens++;
        const a = rectOf(n, m.index, m.index + 1), z = rectOf(n, m.index + m[0].length - 1, m.index + m[0].length);
        if (a && z && Math.abs(a.top - z.top) < a.height * 0.5 && a.left > z.left + 0.5) add('RTL_NUMBER_REVERSED', el, '"' + m[0].slice(0, 30) + '" reads backwards'); } } }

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

  // ---- a Latin token with @, a dot or a slash (a handle, an email, a URL) is isolated: dir="ltr" (its element is laid
  // out left-to-right). "@maya.gelato" in a right-to-left line is drawn "maya.gelato@": the "@" is neutral and takes the
  // direction of the line. Judged when the token shares its text with Hebrew or Arabic, or starts with a neutral sign
  // (@, #); a token that is alone in its element and starts with a letter is drawn in order and is only counted.
  const TOKEN = /[@#]?[A-Za-z0-9][A-Za-z0-9_+-]*(?:[@.\/][A-Za-z0-9_+-]+)+|@[A-Za-z0-9_.]*[A-Za-z0-9_]/g;
  for (const {n, el} of nodes) { if (checked.latin_tokens > 300) break;
    if (cs(el).direction !== 'rtl') continue;
    const v = n.nodeValue, shared = RTLCH.test(v); TOKEN.lastIndex = 0; let m;
    while ((m = TOKEN.exec(v)) && checked.latin_tokens <= 300) { const t = m[0];
      if (!/[A-Za-z]{2}/.test(t) || !/[@.\/]/.test(t)) continue;
      checked.latin_tokens++;
      if (shared || /^[@#]/.test(t)) add('RTL_LATIN_TOKEN', el, '"' + t.slice(0, 30) + '" is not in dir="ltr"'); } }

  // ---- arrows: judged only when BOTH their meaning and their direction are known; every other arrow is counted in
  // checked.icons_unjudged and never passed. Meaning: next or back, from the icon's class / data-icon, else from the
  // accessible text of its link or button, else from the words around it. Direction: from the glyph, or from the
  // left / right in the icon's class (data-points wins), turned over once for every mirroring (scaleX(-1), rotate(180deg))
  // on the icon or its ancestors. In a right-to-left page "next" points left and "back" points right.
  const NEXTW = new Set(['next', 'forward', 'continue', 'more', 'הבא', 'הבאה', 'הלאה', 'המשך', 'להמשך', 'קדימה', 'עוד', 'التالي', 'التالية', 'متابعة', 'المزيد', 'للمتابعة', 'الأمام']);
  const BACKW = new Set(['back', 'prev', 'previous', 'הקודם', 'הקודמת', 'חזרה', 'חזור', 'לחזרה', 'אחורה', 'السابق', 'السابقة', 'رجوع', 'عودة', 'للخلف', 'الخلف']);
  const toks = (s) => String(s || '').toLowerCase().split(/[\s,.:;!?()\[\]"'׳״–—|/_-]+/).filter(Boolean);
  const meaningOf = (words) => { const nx = words.some((w) => NEXTW.has(w)), bk = words.some((w) => BACKW.has(w)); return nx === bk ? null : (nx ? 'next' : 'back'); };
  const flips = (el) => { let k = 0; for (let a = el, i = 0; a && i < 4; a = a.parentElement, i++) { const t = cs(a).transform;
    const m = t && t !== 'none' ? t.match(/matrix\(([^,]+),/) : null; if (m && parseFloat(m[1]) < 0) k++; } return k % 2 === 1; };
  const controlOf = (el) => el.closest('a, button, [role=button], [role=link]');
  const meaningAround = (el) => { const own = meaningOf(toks((el.getAttribute('class') || '') + ' ' + (el.getAttribute('data-icon') || '')));
    if (own) return own; const c = controlOf(el);
    const said = c ? (c.getAttribute('aria-label') || '') + ' ' + (c.getAttribute('title') || '') + ' ' + (c.textContent || '').slice(0, 60)
                   : (el.getAttribute('aria-label') || '') + ' ' + ((el.parentElement && el.parentElement.textContent) || '').slice(0, 40);
    return meaningOf(toks(said)); };
  const label = (el) => { const c = controlOf(el) || el.parentElement; return (c && c.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 20); };
  const judgeArrow = (el, drawn, name) => { const meaning = meaningAround(el);
    if (!drawn || !meaning) { checked.icons_unjudged++; return; }
    checked.icons++; const points = flips(el) ? (drawn === 'left' ? 'right' : 'left') : drawn, want = meaning === 'next' ? 'left' : 'right';
    if (points !== want) add('RTL_ICON_MIRROR', el, 'the "' + name + '" arrow beside "' + label(el) + '" means ' + meaning + ' and points ' + points + '; in a right-to-left page ' + meaning + ' points ' + want); };
  const RIGHTG = /[→➡⟶⇒⮕➔➜➞]/, LEFTG = /[←⬅⟵⇐]/;
  for (const {n, el} of nodes) { if (cs(el).direction !== 'rtl') continue;
    const g = n.nodeValue.match(/[→➡⟶⇒⮕➔➜➞←⬅⟵⇐]/); if (!g) continue;
    judgeArrow(el, RIGHTG.test(g[0]) ? 'right' : 'left', g[0]); }
  for (const el of document.querySelectorAll('[class*=arrow i], [class*=chevron i], [class*=caret i], [class*=next i], [class*=prev i], [class*=back i], [class*=forward i], [data-icon]')) {
    if (!isVis(el) || cs(el).direction !== 'rtl') continue;
    if (el.childNodes.length === 1 && el.firstChild.nodeType === 3 && /[←-⇿➡⟵⟶⬅⮕➔➜➞]/.test(el.firstChild.nodeValue)) continue;     // a glyph: judged above
    const name = toks((el.getAttribute('class') || '') + ' ' + (el.getAttribute('data-icon') || ''));
    if (!name.some((w) => /^(arrow|arrows|chevron|caret|angle|next|prev|previous|back|forward)$/.test(w))) continue;       // "background" is not an arrow
    if (name.some((w) => /^(up|down|top|bottom|expand|collapse|toggle|sort)$/.test(w))) continue;                 // vertical: no side
    const pts = (el.getAttribute('data-points') || '').toLowerCase();
    const left = pts ? pts === 'left' : name.includes('left'), right = pts ? pts === 'right' : name.includes('right');
    judgeArrow(el, left === right ? null : (left ? 'left' : 'right'), name.join('-').slice(0, 24)); }

  // ---- logical CSS: no physical left/right where a logical property exists
  const PHYS = {'margin-left': 'margin-inline-start', 'margin-right': 'margin-inline-end', 'padding-left': 'padding-inline-start', 'padding-right': 'padding-inline-end',
    'border-left': 'border-inline-start', 'border-right': 'border-inline-end', 'border-left-width': 'border-inline-start-width', 'border-right-width': 'border-inline-end-width',
    'border-left-color': 'border-inline-start-color', 'border-right-color': 'border-inline-end-color', 'border-left-style': 'border-inline-start-style', 'border-right-style': 'border-inline-end-style',
    'left': 'inset-inline-start', 'right': 'inset-inline-end', 'float': 'float:inline-start|inline-end', 'clear': 'clear:inline-start|inline-end', 'text-align': 'text-align:start|end'};
  const declared = (css) => { const o = {}; for (const part of css.split(';')) { const i = part.indexOf(':'); if (i > 0) o[part.slice(0, i).trim().toLowerCase()] = part.slice(i + 1).trim().toLowerCase(); } return o; };
  const physical = (css) => { const d = declared(css), bad = [];
    const centred = /translate(x)?\(\s*-50%/.test(d.transform || '') || /^-50%/.test(d.translate || '');         // left:50% + translateX(-50%) centres in either direction
    for (const [p, v] of Object.entries(d)) { if (!(p in PHYS)) continue;
      if (centred && (p === 'left' || p === 'right') && v === '50%') continue;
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

# Runs inside the sandbox (browser profile). Starts the product like the preview does, opens the SERVED pages with
# page.goto and prints one line: "OMNI_RTL <json>". Free of omni_prod imports.
SCRIPT = r'''
import json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
AUDIT = r"""__AUDIT__"""
SIZES = __SIZES__
MAX = __MAX__
MAX_PAGES = int(os.environ.get("OMNI_RTL_MAX_PAGES") or __MAX_PAGES__)
if MAX_PAGES < 1:
    raise ValueError("OMNI_RTL_MAX_PAGES must be at least 1, not %d" % MAX_PAGES)
NOT_HTML = (".css", ".js", ".mjs", ".json", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico", ".pdf", ".zip", ".xml",
            ".txt", ".mp4", ".mp3", ".woff", ".woff2", ".ttf")
LINKS = "() => [...document.querySelectorAll('a[href]')].map((a) => a.href)"
out = {"pages": [], "errors": [], "skipped": [], "blocked_external": 0, "fatal": None}
c = json.load(open(".omni/project.json", encoding="utf-8"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%d" % port


def label_of(url):
    parts = urllib.parse.urlsplit(url)
    return (parts.path or "/") + ("?" + parts.query if parts.query else "")


def measure_page(ctx, url, first):
    entry = {"path": label_of(url), "applicable": False, "script": None, "findings": [], "checked": {}}
    links, bad = [], []
    page = ctx.new_page()
    page.on("pageerror", lambda e: out["errors"].append(("uncaught: " + str(e))[:160]))
    page.on("response", lambda r: bad.append("%s %s answered HTTP %d" % (r.request.resource_type, label_of(r.url), r.status))
            if r.request.resource_type in ("stylesheet", "script") and r.url.startswith(base + "/") and r.status >= 400 else None)
    page.on("requestfailed", lambda q: bad.append("%s %s did not load (%s)" % (q.resource_type, label_of(q.url), q.failure))
            if q.resource_type in ("stylesheet", "script") and q.url.startswith(base + "/") else None)
    try:
        resp = page.goto(url, wait_until="load", timeout=15000)
        if resp is None or resp.status >= 400:
            entry["error"] = "GET %s answered HTTP %s" % (entry["path"], resp.status if resp is not None else "nothing")
            return entry, links
        kind = (resp.headers.get("content-type") or "").lower()
        if "html" not in kind:
            entry["error" if first else "not_html"] = "GET %s is not an HTML page (Content-Type %r)" % (entry["path"], kind[:40])
            return entry, links
        try:
            page.wait_for_load_state("networkidle", timeout=2500)
        except Exception:
            pass
        page.wait_for_timeout(250)
        if bad:
            entry["error"] = "the page's own " + "; ".join(bad[:3])
            return entry, links
        if first:
            links = page.evaluate(LINKS)
        merged = {}
        for width, full in SIZES:
            page.set_viewport_size({"width": width, "height": 800})
            page.wait_for_timeout(120)
            r = page.evaluate(AUDIT, {"full": full})
            entry["applicable"] = entry["applicable"] or r["applicable"]       # a width may hide text: applicable at ANY width
            if r["applicable"]:
                entry["script"] = r["script"]
            for k, v in r["checked"].items():
                entry["checked"][k] = max(entry["checked"].get(k, 0), v)
            for f in r["findings"]:
                key = (f["kind"], f["at"], f["detail"])
                merged.setdefault(key, dict(f, viewports=[]))["viewports"].append(width)
        entry["findings"] = list(merged.values())[:MAX]
        entry["finding_count"] = len(merged)
    except Exception as exc:
        entry["error"] = (type(exc).__name__ + ": " + str(exc))[:200]
    finally:
        page.close()
    return entry, links


def measure_once_more(ctx, url, first):
    """A navigation that timed out or broke is tried ONCE more (a loaded machine; a 404 or a missing stylesheet is not
    retried: that is the product's answer)."""
    entry, links = measure_page(ctx, url, first)
    if str(entry.get("error", "")).split(":")[0] in ("TimeoutError", "Error"):
        entry, links = measure_page(ctx, url, first)
    return entry, links


def run_browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                              args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1, locale="he-IL")

        def route(r):
            if r.request.url.startswith((base + "/", "data:", "about:", "blob:")) or r.request.url == base:
                r.continue_()
            else:
                out["blocked_external"] += 1
                r.abort()
        ctx.route("**/*", route)
        home, links = measure_once_more(ctx, base + "/", True)
        out["pages"].append(home)
        if not home.get("error"):
            queue, seen = [], {"/"}
            for href in links:
                parts = urllib.parse.urlsplit(href)
                if not href.startswith(base + "/") or os.path.splitext(parts.path)[1].lower() in NOT_HTML:
                    continue
                label = label_of(href)
                if label not in seen:
                    seen.add(label)
                    queue.append((label, base + label))
            for label, url in queue[:MAX_PAGES - 1]:
                entry, _ = measure_once_more(ctx, url, False)
                if entry.get("not_html"):
                    out["skipped"].append({"path": label, "reason": entry["not_html"]})
                else:
                    out["pages"].append(entry)
            for label, _ in queue[MAX_PAGES - 1:][:30]:
                out["skipped"].append({"path": label, "reason": "beyond the limit of %d pages" % MAX_PAGES})
            if len(queue) - (MAX_PAGES - 1) > 30:
                out["skipped"].append({"path": "...", "reason": "%d more pages beyond the limit" % (len(queue) - (MAX_PAGES - 1) - 30)})
        b.close()


try:
    for _ in range(60):
        if srv.poll() is not None:
            out["fatal"] = "the product's server exited with code %s before it answered" % srv.returncode
            break
        try:
            urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2)
            break
        except urllib.error.HTTPError:
            break
        except Exception:
            time.sleep(0.5)
    else:
        out["fatal"] = "the product's server did not answer within 30s"
    if not out["fatal"]:
        run_browser()
except Exception as exc:
    out["fatal"] = ("the browser run failed: " + type(exc).__name__ + ": " + str(exc))[:240]
finally:
    if srv.poll() is None:
        srv.terminate()
print("OMNI_RTL " + json.dumps(out, ensure_ascii=False))
'''.replace('__AUDIT__', AUDIT_JS).replace('__SIZES__', repr(list(SIZES))).replace('__MAX__', str(MAX_FINDINGS_PER_PAGE)).replace('__MAX_PAGES__', str(MAX_PAGES))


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
    """The verdict of one parsed run: {'status', 'pages': n, 'findings': [{page, kind, at, detail, viewports}], 'not_run': [...],
    'skipped': [{path, reason}], 'truncated': {page: findings left out}, 'not_judged': {'icons': n}, 'blocked_external': n}.
    A page that errored (it did not load, a local stylesheet or script of it did not load) is NOT judged and says why; the
    server that never answered is the same. Any such reason with nothing found makes the run NOT_RUN -- never a pass,
    never NOT_APPLICABLE. Each page keeps at most MAX_FINDINGS_PER_PAGE findings; the rest are counted in 'truncated'."""
    findings, not_run, applicable, icons, truncated = [], [], 0, 0, {}
    if data.get('fatal'):
        not_run.append(str(data['fatal'])[:300])
    elif not data['pages']:
        not_run.append('the run measured no page')
    for entry in data['pages']:
        if entry.get('error'):
            not_run.append(f"{entry.get('path')}: {entry['error']}")
            continue
        if entry.get('applicable'):
            applicable += 1
        icons += int((entry.get('checked') or {}).get('icons_unjudged') or 0)
        own = []
        for f in entry.get('findings') or ():
            if f.get('kind') not in CODES:
                raise ValueError(f"rtl_verify: the audit reported an undeclared code {f.get('kind')!r}")
            own.append({'page': entry.get('path'), **f})
        total = max(int(entry.get('finding_count') or 0), len(own))
        if total > MAX_FINDINGS_PER_PAGE:
            truncated[str(entry.get('path'))] = total - MAX_FINDINGS_PER_PAGE
        findings += own[:MAX_FINDINGS_PER_PAGE]
    if findings:
        status = 'fail'
    elif not_run:
        status = 'NOT_RUN'
    else:
        status = 'pass' if applicable else 'NOT_APPLICABLE'
    return {'status': status, 'findings': findings, 'not_run': not_run, 'pages': len(data['pages']), 'applicable_pages': applicable,
            'skipped': [s for s in data.get('skipped') or () if isinstance(s, dict)][:40], 'truncated': truncated,
            'not_judged': {'icons': icons}, 'blocked_external': int(data.get('blocked_external') or 0)}


class CouldNotRun(Exception):
    """The measurement printed no report: NOT_RUN, never a pass."""


_RTL_LETTER = re.compile('[֐-׿؀-ۿݐ-ݿיִ-﷿ﹰ-ﻼ]')
_RTL_MARK = re.compile(r"""dir\s*=\s*["']?\s*rtl|direction\s*:\s*rtl|lang\s*=\s*["']?\s*(?:he|iw|ar)\b""", re.I)


def may_be_rtl(repository: dict) -> str | None:
    """Why this repository may hold a Hebrew or Arabic page, or None when it cannot (no browser is then started). Read
    from the source of EVERY file, not from its HTML pages: an app whose script writes its page holds the words in the
    script. Sound by construction: it says "cannot" only when no file has ten Hebrew or Arabic letters and none says
    dir="rtl", direction:rtl or lang="he"/"iw"/"ar"; any doubt runs the browser."""
    letters = 0
    for path, text in repository.items():
        if not isinstance(text, str) or path.startswith('.omni/_sandbox/'):
            continue
        if _RTL_MARK.search(text):
            return f'{path} names a right-to-left direction or language'
        letters += len(_RTL_LETTER.findall(text))
        if letters >= 10:
            return f'{path} holds Hebrew or Arabic text'
    return None


def measure(run, repository: dict) -> dict:
    """Stage the script into the snapshot, run it in the browser profile (it serves the product and opens the pages) and
    judge what it printed. `run` is the sandbox's `_run(repository, argv, label, profile=...)`. Raises CouldNotRun when no
    report came back."""
    staged, argv = staged_script(dict(repository), 'rtl_verify', SCRIPT)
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

    def _not_run(self, reason: str, report, **more):
        self.last_rtl = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': reason[:300], **more}
        _LOG.warning('RTL_NOT_RUN mode=%s reason=%s', self.mode, reason[:300])
        if self.mode != 'block':
            return report
        from .verification_verdict import unverified      # NOT_RUN is not PASS
        return unverified(ACCEPTANCE_ID, reason, report.build_log)

    def check(self, *, repository, report):
        why = may_be_rtl(repository)
        if why is None:
            self.last_rtl = {'status': 'NOT_APPLICABLE', 'mode': self.mode, 'browser_started': False,
                             'reason': 'no file of the product has Hebrew or Arabic text or a right-to-left direction or language; no browser was started'}
            _LOG.info('RTL_VERIFY mode=%s status=NOT_APPLICABLE browser_started=False', self.mode)
            return report
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            return self._not_run('no sandbox runner', report, browser_started=False)
        if not isinstance(repository.get('.omni/project.json'), str):
            return self._not_run('the product has no .omni/project.json, so its preview cannot be served and measured', report,
                                 browser_started=False)
        try:
            verdict = measure(run, repository)
        except CouldNotRun as exc:
            return self._not_run(str(exc), report, browser_started=True)
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)               # a cancel, a deadline or a budget stop ends the build; it is not a result
            return self._not_run(f'the right-to-left run could not start: {type(exc).__name__}: {exc}', report, browser_started=False)
        self.last_rtl = {**verdict, 'mode': self.mode, 'browser_started': True, 'why_measured': why}
        _LOG.info('RTL_VERIFY mode=%s status=%s findings=%d pages=%d not_measured=%d blocked_external=%d', self.mode,
                  verdict['status'], len(verdict['findings']), verdict['pages'], len(verdict['skipped']), verdict['blocked_external'])
        if verdict['skipped'] or verdict['truncated']:
            _LOG.warning('RTL_PAGES_NOT_MEASURED mode=%s skipped=%s truncated=%s', self.mode,
                         '; '.join(f"{s.get('path')} ({s.get('reason')})" for s in verdict['skipped']), verdict['truncated'])
        if verdict['status'] == 'NOT_RUN':
            return self._not_run('; '.join(verdict['not_run']), report, skipped=verdict['skipped'], browser_started=True)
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
