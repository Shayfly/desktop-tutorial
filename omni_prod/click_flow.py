"""FLOW: the actions of a built page are clicked in real Chromium, and what each one did is checked
(warehouse 148, competitor research; the owner, 2026-11-28: "build everything so 148AI beats every competitor").

A page can look finished and do nothing: a button with no handler, a link to "#", an anchor to an id that is not on the
page, a menu button that opens no menu, a form that sends nothing, a phone or WhatsApp link that dials a number the
customer never gave. The static gates see the markup (G11 reads the links); the browser probe (browser_probe) fills and
submits the forms. Nothing CLICKED the rest. This gate does, with the same sandbox runner and the same browser profile
as browser_probe and game_runtime (staged_script + `_run(profile='browser')`): it is not a second runner.

The rule the code keeps: something that was not observed is NOT_RUN with its reason, never a pass; and every action that
is not judged is NAMED in the evidence (not_run, not_clicked, left_out, or promises with status `external`).

The actions are DERIVED, never listed by hand:
  from the rendered page   the visible links, buttons, menu toggles and forms of `/` and of the pages `/` links to (same
                           origin, at most MAX_PAGES pages), enumerated in the browser at a phone and a computer width
                           (a link inside a menu is reached through its toggle); each is scrolled into view, then clicked
                           on a fresh load, and what it did is recorded: a hash change, a scroll the click itself caused, a
                           changed page, a request that succeeded, a navigation (with its status), a popup, a dialog, an
                           opened aria-expanded. Every request that leaves the product is aborted and recorded, so nothing
                           real is contacted: a link that goes outside is recorded as "external, not followed" (its own
                           outcome; it is neither a pass nor a failure of the page);
  from the approved facts  fact_canon.build_canon(the approved request): each phone must have a tel: link that dials
                           it, WhatsApp (when the request asks for it) a link that opens a chat with a phone of the
                           canon, a shown e-mail a mailto: link; and every tel:, mailto: and WhatsApp link or form action
                           the page has must point at an approved fact (with no approved phone, a tel: link is a mismatch).

Codes (each is written for the repair model here, and for the customer in gate_words):
  FLOW_DEAD_BUTTON       a button was clicked and nothing changed
  FLOW_DEAD_LINK         a link to "#", to javascript:, or whose click is cancelled, changed nothing
  FLOW_ANCHOR_MISSING    a link to #name, and no visible element of the page has that name (and the link is not a route
                         the page itself handles: a hash that changed together with the page)
  FLOW_LINK_BROKEN       a link inside the product answered 4xx or 5xx (in a popup too)
  FLOW_FORM_NO_ACTION    a form was filled and sent and nothing happened (no action, or an action that answers an error)
  FLOW_MENU_DEAD         a menu button that opens nothing, or names (aria-controls) an element that does not exist
  FLOW_CONTACT_MISMATCH  a tel:, mailto: or WhatsApp address that is not one of the approved facts
  FLOW_CONTACT_MISSING   an approved phone, WhatsApp or shown e-mail that no link of the page reaches
  FLOW_PAGE_ERROR        the page's own script raised an error (a finding about the product; the probe's own failure is
                         never this: it is listed as "the probe stopped")

Limits, said and listed in the evidence, never hidden:
  - The effect is not judged to be the RIGHT one (a button that shows a wrong message), only that it is not nothing; an
    action reached only by a keyboard or a hover is not clicked.
  - Waiting is bounded: a page gets SETTLE_MAX_MS to stop changing and to show its first action (a page that renders
    its buttons from a script is waited for, the time is recorded), a fresh load SETTLE_FRESH_MS more, and a click
    SLOW_MS to show an effect (a handler slower than that reads as dead; the wait is recorded for each action).
  - A page that changes by itself (a ticker, a carousel) is watched for LEARN_MS before the first click; a click whose only
    visible result is something the page does by itself is NOT_RUN, said, never a pass and never dead. A change slower
    than the watch is not learned.
  - Per page state at most MAX_ENUM elements are listed, MAX_ACTIONS actions are clicked per viewport and MAX_PAGES pages
    are walked, inside WALL_SECONDS; what a cap or the wall cut is listed as not_run with the reason. A disabled button
    is listed as not_clicked (it is a state of the page, not a gap in the walk).
  - A page that loads an address outside the product (a script from a CDN) loses it: the request is aborted and listed as
    blocked_on_load. An action that did nothing on such a page is NOT_RUN ("may depend on the blocked script"), not dead.
  - An address outside the product is never contacted, so what is behind it is not checked.
  - Cost: the walk is two sandbox browser runs (phone, desktop), each capped by the sandbox at 150 s, per execute() whose
    inner chain passed. The gate is installed after every gate that can fail a build (worker_tasks; G-APPLE, which only warns and
    must stay last, is outside it), so in warn mode that is once per build, on the round everything else passed; in block mode once per such round (at most 1 + max repair rounds, and each repair candidate).
    Its time is part of the build's time budget; it is not started when the budget is already used (NOT_RUN, said).

Per-criterion attribution (warehouse 106): a finding is attributed only to the approved acceptance criteria whose own
text names the thing it is about (its phone number, its address, its label, its anchor); never to all of them. A criterion
no finding names is not marked passed by this gate: it is not judged by it.

A new gate enters at warn (skill_units.gate.CALIBRATING, the owner's rule of 2026-11-16): its findings go to the log and to
the evidence of every build, and it blocks only after three calibration builds. OMNI_GATE_FLOW = block | warn | off; any
other value raises.
"""
from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import replace
from urllib.parse import unquote, urlsplit

from .sandbox_script import staged_script

GATE = 'FLOW'
ACCEPTANCE_PREFIX = 'gate-FLOW-'
CODES = ('FLOW_DEAD_BUTTON', 'FLOW_DEAD_LINK', 'FLOW_ANCHOR_MISSING', 'FLOW_LINK_BROKEN', 'FLOW_FORM_NO_ACTION',
         'FLOW_MENU_DEAD', 'FLOW_CONTACT_MISMATCH', 'FLOW_CONTACT_MISSING', 'FLOW_PAGE_ERROR')
VIEWPORTS = {'phone': (390, 844, True), 'desktop': (1280, 800, False)}
MAX_ACTIONS = 40                # actions clicked per viewport (all pages)
MAX_ENUM = 80                   # elements looked at per page state
MAX_PAGES = 4                   # `/` and the pages it links to, same origin
WALL_SECONDS = 90               # per viewport
CTL_SETTLE_MS = 1000           # an opened menu's slide-in is waited for this long at most before it is measured (MENU_INSIDE)
MENU_INSIDE = 0.5              # an opened menu with less of its area on the screen is not open for the visitor
MENU_EDGE_PX = 2               # a side drawer of a right-to-left page opens from the right edge: its right side within this of the window's
SETTLE_MS = 450                 # what a click may take to show its effect; also the length of the watch before the click
SLOW_MS = 1500                  # a handler slower than this reads as dead
SETTLE_MAX_MS = 4000            # a page's first load: to stop changing and to show its first action
SETTLE_FRESH_MS = 1000          # a fresh load before a click
QUIET_MS = 400                  # no DOM change for this long = the page has settled
LEARN_MS = 1500                 # a settled page is watched this long for changes it makes by itself
MIN_SECONDS_LEFT = 300           # the walk (two browser runs, up to 150 s each) needs this much before the build's hard stop
MAX_FINDINGS = 40
MAX_NOT_RUN = 40                # not_run entries the probe prints; the rest are counted
MAX_OUTPUT = 90000              # the probe's one line stays under this (the sandbox keeps the last 100k characters)
MAX_TEXT = 20000
CLICK_TIMEOUT_MS = 2500
LIMITS = {'max_actions': MAX_ACTIONS, 'max_enum': MAX_ENUM, 'max_pages': MAX_PAGES, 'wall_s': WALL_SECONDS,
          'settle_ms': SETTLE_MS, 'slow_ms': SLOW_MS, 'settle_max_ms': SETTLE_MAX_MS, 'settle_fresh_ms': SETTLE_FRESH_MS,
          'quiet_ms': QUIET_MS, 'learn_ms': LEARN_MS, 'click_ms': CLICK_TIMEOUT_MS, 'max_text': MAX_TEXT,
          'max_not_run': MAX_NOT_RUN, 'max_output': MAX_OUTPUT, 'ctl_settle_ms': CTL_SETTLE_MS}
_LOG = logging.getLogger(__name__)


def is_own_origin(u, port):
    """True for the product's own server, decided by scheme, host and port (never by a prefix of the text: a port that
    continues, a user name before an @ and a look-alike host are other origins), and for data:, blob: and about:."""
    from urllib.parse import urlsplit
    if str(u).lower().startswith(('data:', 'blob:', 'about:')):
        return True
    try:
        s = urlsplit(str(u))
        p = s.port
    except ValueError:
        return False
    return (s.scheme == 'http' and s.username is None and s.password is None
            and s.hostname in ('127.0.0.1', 'localhost') and p == port)


# Runs inside the sandbox (browser profile). argv[1] = viewport name. Prints one line: "CLICK-FLOW <json>".
_PROBE = r'''
import atexit, json, os, re, signal, subprocess, sys, tempfile, time, urllib.request
from urllib.parse import urlsplit, urljoin
#OWN#
VIEW = #VIEWPORTS#[sys.argv[1]]
LIM = #LIMITS#
START = time.time()
c = json.load(open(".omni/project.json"))
port = int(c["port"])
scratch = (os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir())
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=scratch, PYTHONDONTWRITEBYTECODE="1")
base = "http://127.0.0.1:%d" % port
# Something already answers on the product's port: it is not the product (a server left behind by an earlier run, or another
# process). Starting ours would fail to bind and the readiness check below would pass against THAT server, and the walk would
# judge a page that is not the product's. Said, and the viewport is NOT_RUN (2026-12-04: a leftover app.py on 18491 made a page
# with no action at all read 'partial').
import socket
def _answers():
    _s = socket.socket(); _s.settimeout(1)
    try: return _s.connect_ex(("127.0.0.1", port)) == 0
    finally: _s.close()
busy = _answers()
for _ in range(4):                       # the previous viewport's server may still be going down: give it a moment
    if not busy: break
    time.sleep(0.5); busy = _answers()
# Its own session: the whole process group can be taken down at the end, grandchildren included. A new session is also out of
# reach of a signal sent to the probe's group, so the cleanup is wired (review of #664, S1, SF1): the server's whole group is
# stopped at exit and on a normal end (_stop_server) and on SIGTERM/SIGINT (the handler stops it, then the signal does what it
# would have done; the test runner's timeout path sends SIGTERM first for that reason). When the probe is killed outright
# (SIGKILL: no handler) only the server's own process dies, through PR_SET_PDEATHSIG on Linux; a child it forked is NOT reached.
srv = None
def _stop_server():
    global srv
    if srv is None: return
    for _sig in (signal.SIGTERM, signal.SIGKILL):
        try: os.killpg(srv.pid, _sig)
        except OSError: break
        try: srv.wait(3); break
        except Exception: pass
    srv = None
def _on_signal(signum, frame):
    _stop_server()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
_probe_stderr = os.dup(2)                # the server's own stderr is /dev/null: a refusal below is said on the probe's
def _die_with_the_probe():
    try:
        import ctypes
        _rc = ctypes.CDLL(None, use_errno=True).prctl(1, int(signal.SIGKILL))      # PR_SET_PDEATHSIG
        if _rc != 0:
            os.write(_probe_stderr, b"click-flow: PR_SET_PDEATHSIG refused (rc=%d): a killed probe leaves its server\n" % _rc)
    except Exception as _e:              # no libc or no prctl (not Linux): said, and the other two cleanups still apply
        try: os.write(_probe_stderr, ("click-flow: PR_SET_PDEATHSIG unavailable (%s)\n" % _e).encode())
        except Exception: pass
atexit.register(_stop_server)
for _s in (signal.SIGTERM, signal.SIGINT):
    signal.signal(_s, _on_signal)
if not busy:
    srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           start_new_session=True, preexec_fn=_die_with_the_probe)
out = {"viewport": sys.argv[1], "started": False, "errors": [], "page_errors": [], "links": [], "text": "", "actions": [],
       "not_run": [], "not_clicked": [], "left_out": [], "pages": [], "blocked_on_load": [], "enumerated": 0,
       "settle_limit_ms": LIM["settle_max_ms"]}
if busy:
    out["errors"].append("port %d already answers before the product was started: another process holds it" % port)
for _ in range(0 if busy else 40):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); out["started"] = True; break
    except Exception:
        if srv is None or srv.poll() is not None: break
        time.sleep(0.5)
INIT = """(() => {
  const sig = (m) => { let e = m.target; if (e && e.nodeType !== 1) e = e.parentElement; if (!e) return null;
    if (m.type === 'attributes' && /^data-omni-flow/.test(m.attributeName)) return null;
    const p = []; for (let i = 0; e && e.nodeType === 1 && i < 8; i++, e = e.parentElement) { let n = 1;
      for (let s = e.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === e.tagName) n++;
      p.push(e.tagName.toLowerCase() + n); }
    return p.reverse().join('>') + '|' + (m.type === 'attributes' ? 'a:' + m.attributeName : (m.type === 'childList' ? 'c' : 't')); };
  const q = window.__omniQuiet = {last: performance.now(), sigs: {}, sig: sig};
  try { new MutationObserver((list) => { for (const m of list) { const s = sig(m); if (s) { q.last = performance.now(); q.sigs[s] = (q.sigs[s] || 0) + 1; } } })
    .observe(document, {attributes: true, childList: true, characterData: true, subtree: true}); } catch (e) {}
})();"""
ENUM = """(max) => {
  const vis = (el) => { const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0; };
  const path = (el) => { const p = []; let e = el; for (let i = 0; e && e.nodeType === 1 && e !== document.body && i < 14; i++, e = e.parentElement) {
      let n = 1; for (let s = e.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === e.tagName) n++;
      p.push(e.tagName.toLowerCase() + n); } return p.reverse().join('>'); };
  for (const old of document.querySelectorAll('[data-omni-flow]')) old.removeAttribute('data-omni-flow');
  const seen = new Set(); const dups = {}; const out = []; const skipped = []; let n = 0;
  const add = (el, tag, text, href) => {
    const same = [tag, href, text].join('|'); dups[same] = (dups[same] || 0) + 1;
    const key = [tag, href, text, el.id || '', el.getAttribute('action') || '', path(el)].join('|');
    if (seen.has(key)) return;
    seen.add(key);
    if (out.length >= max) { if (skipped.length < 60) skipped.push({tag: tag, text: text, href: href, why: 'cap'}); return; }
    el.setAttribute('data-omni-flow', String(n));
    out.push({n: n++, key: key, nth: dups[same], tag: tag, text: text, href: href, id: el.id || '', role: el.getAttribute('role') || '',
      expanded: el.getAttribute('aria-expanded'), controls: el.getAttribute('aria-controls') || '',
      label: el.getAttribute('aria-label') || '', same_origin: tag === 'a' ? el.origin === location.origin : null,
      target: el.getAttribute('target') || '', download: el.hasAttribute('download'),
      action: tag === 'form' ? (el.getAttribute('action') || '') : null,
      method: tag === 'form' ? (el.getAttribute('method') || 'get').toLowerCase() : null,
      anchor: (tag === 'a' && href && href.charAt(0) === '#' && href.length > 1) ? href.slice(1) : null}); };
  const label = (el) => { const t = (el.innerText || el.value || '').replace(/\\s+/g, ' ').trim(); const a = (el.getAttribute('aria-label') || el.title || '').trim();
    return (/[\\p{L}\\p{N}]/u.test(t) ? t : (a || t)).slice(0, 80); };
  const sel = 'a[href], button, [role=button], input[type=button], input[type=submit], summary, [onclick], [aria-expanded], [aria-controls]';
  for (const el of document.querySelectorAll(sel)) {
    if (!vis(el)) continue;
    const tag = el.tagName.toLowerCase();
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') { if (skipped.length < 60) skipped.push({tag: tag, text: label(el), href: null, why: 'disabled'}); continue; }
    if ((tag === 'button' || tag === 'input') && el.type === 'submit' && el.closest('form')) continue;
    add(el, tag, label(el), tag === 'a' ? el.getAttribute('href') : null);
  }
  for (const f of document.forms) { if (!vis(f)) continue;
    const b = f.querySelector('[type=submit], button:not([type])');
    add(f, 'form', b ? label(b) : (f.id || f.getAttribute('name') || ''), null); }
  return {items: out, skipped: skipped}; }"""
LINKS = """() => [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).slice(0, 300)"""
TEXT = """(max) => (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').trim().slice(0, max)"""
ANCHOR = """(id) => { let name = id; try { name = decodeURIComponent(id); } catch (e) {}
  if (name === 'top') return {exists: true, visible: true};
  const e = document.getElementById(name) || document.getElementsByName(name)[0];
  if (!e) return {exists: false, visible: false};
  const s = getComputedStyle(e); const r = e.getBoundingClientRect();
  return {exists: true, visible: s.display !== 'none' && s.visibility !== 'hidden' && !e.hidden && (r.width > 0 || r.height > 0)}; }"""
ELSTATE = """(n) => { const el = document.querySelector('[data-omni-flow="' + n + '"]'); if (!el) return null;
  const cid = el.getAttribute('aria-controls'); const ctl = cid ? document.getElementById(cid) : null;
  let shown = null;
  if (ctl) { const s = getComputedStyle(ctl); const r = ctl.getBoundingClientRect();
    shown = s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0 && !ctl.hidden; }
  let box = null;      // where the opened menu is (2026-12-25): a drawer that is "shown" but off the screen, or on the wrong side of a right-to-left page
  if (ctl && shown) { const vw = innerWidth, vh = innerHeight, r = ctl.getBoundingClientRect();
    const iw = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0)), ih = Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
    box = {left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width), height: Math.round(r.height), vw: vw, vh: vh,
           inside: (r.width * r.height) ? (iw * ih) / (r.width * r.height) : 0, rtl: getComputedStyle(ctl).direction === 'rtl'}; }
  return {expanded: el.getAttribute('aria-expanded'), ctl_exists: cid ? !!ctl : null, ctl_shown: shown, box: box}; }"""
# a menu that slides in is measured where it stops: true once no animation of it, of what it holds or of what holds it (a drawer moved by its
# wrapper) is running. Polled by Playwright's wait_for_function with ITS timeout (LIM["ctl_settle_ms"]): a page that replaces setTimeout or runs
# an endless animation cannot hold the probe (review of 2026-12-25).
CTL_SETTLE = """(n) => { const el = document.querySelector('[data-omni-flow="' + n + '"]'); if (!el) return true;
  const cid = el.getAttribute('aria-controls'); const ctl = cid ? document.getElementById(cid) : null;
  if (!ctl || !document.getAnimations) return true;
  return !document.getAnimations().some(a => a.playState === 'running' && a.effect && a.effect.target
    && (a.effect.target.contains(ctl) || ctl.contains(a.effect.target))); }"""
SCROLL_TO = """(n) => { const el = document.querySelector('[data-omni-flow="' + n + '"]');
  if (el) el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'}); return [scrollX, scrollY]; }"""
SCROLL_AT = """() => [scrollX, scrollY]"""
QUIET = """() => performance.now() - window.__omniQuiet.last"""
LEARN_START = """() => { window.__omniQuiet.sigs = {}; return true; }"""
LEARN_READ = """() => Object.keys(window.__omniQuiet.sigs).slice(0, 200)"""
RECORD = """(arg) => { const q = window.__omniQuiet;
  const f = window.__omniFlow = {phase: 'ambient', known: {}, amb: {}, clk: {}, opens: [], ev: null, submit: null, page_prevented: null,
    hash: location.hash, y: scrollY, x: scrollX};
  for (const s of arg.known) f.known[s] = 1;
  if (arg.protocol) { const el = document.querySelector('[data-omni-flow="' + arg.n + '"]');
    if (el) el.addEventListener('click', (e) => { f.page_prevented = e.defaultPrevented; e.preventDefault(); }); }
  window.open = (u) => { f.opens.push(String(u || '')); return null; };
  new MutationObserver((list) => { for (const m of list) { const s = q.sig(m); if (!s) continue;
    const bag = f.phase === 'click' ? f.clk : f.amb; bag[s] = (bag[s] || 0) + 1; } })
    .observe(document, {attributes: true, childList: true, characterData: true, subtree: true});
  window.addEventListener('click', (e) => { f.ev = e; f.y = scrollY; f.x = scrollX; }, true);
  window.addEventListener('submit', (e) => { f.submit = e; }, true);
  return true; }"""
PHASE_CLICK = """() => { window.__omniFlow.phase = 'click'; return true; }"""
STATE = """() => { const f = window.__omniFlow; if (!f) return null;
  const novel = Object.keys(f.clk).filter(s => !(s in f.known) && !(s in f.amb)).length;
  return {novel: novel, clk: Object.keys(f.clk).length, amb: Object.keys(f.amb).length, known: Object.keys(f.known).length,
    hash: location.hash, hash0: f.hash, dy: Math.abs(scrollY - f.y) + Math.abs(scrollX - f.x), opens: f.opens.slice(0, 3),
    prevented: f.page_prevented !== null ? f.page_prevented : (f.ev ? f.ev.defaultPrevented : null), submitted: !!f.submit, submit_prevented: f.submit ? f.submit.defaultPrevented : null}; }"""
FILL = """(n) => { const f = document.querySelector('[data-omni-flow="' + n + '"]'); if (!f || f.tagName !== 'FORM') return {filled: 0, valid: null, has_submit: false};
  let k = 0;
  for (const el of f.elements) {
    if (el.disabled || el.type === 'hidden' || el.type === 'submit' || el.type === 'button' || el.type === 'file') continue;
    const key = ((el.name || '') + ' ' + (el.id || '') + ' ' + (el.placeholder || '')).toLowerCase(); let v = null;
    if (el.tagName === 'SELECT') { const o = [...el.options].find(o => o.value && !o.disabled); if (o) v = o.value; }
    else if (el.type === 'checkbox' || el.type === 'radio') { if (el.required || el.type === 'radio') { el.checked = true; k++; } continue; }
    else if (el.type === 'number' || el.type === 'range') { const lo = el.min !== '' ? Number(el.min) : 1; const hi = el.max !== '' ? Number(el.max) : lo + 10; v = String(Math.min(hi, Math.max(lo, lo + 1))); }
    else if (el.type === 'date') { const d = new Date(); d.setDate(d.getDate() + 2); v = d.toISOString().slice(0, 10); }
    else if (el.type === 'time') v = '10:00';
    else if (el.type === 'email' || /mail/.test(key)) v = 'user1@example.com';
    else if (el.type === 'tel' || /phone|tel|טלפון|נייד/.test(key)) v = '0501234510';
    else if (el.type === 'url') v = 'https://example.com/1';
    else if (el.type === 'password') v = 'Passw0rd-1';
    else v = 'בדיקה 1';
    if (v !== null) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); k++; }
  }
  const b = f.querySelector('[type=submit], button:not([type])'); if (b) b.setAttribute('data-omni-flow-submit', '1');
  return {filled: k, valid: f.checkValidity(), has_submit: !!b}; }"""
MENU_WORDS = "(?:menu|nav|burger|hamburger|תפריט|ניווט)"
IN_FORM_SUBMIT = """(n) => !!document.querySelector('[data-omni-flow="' + n + '"] [data-omni-flow-submit]')"""
REQUEST_SUBMIT = """(n) => document.querySelector('[data-omni-flow="' + n + '"]').requestSubmit()"""
FILE_EXT = re.compile(r"\.(?:pdf|zip|png|jpe?g|gif|webp|svg|ico|mp[34]|webm|css|js|json|xml|txt|docx?|xlsx?)$", re.I)
if out["started"]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                              args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        ctx = b.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2], locale="he-IL")
        ctx.add_init_script(INIT)
        ext, resp, dialogs, popups, downloads = [], [], [], [], []
        blocked_scripts = {}
        def on_route(route):
            u = route.request.url
            if is_own_origin(u, port):
                route.continue_()
            else:
                ext.append({"url": u[:200], "type": route.request.resource_type}); route.abort()
        ctx.route("**/*", on_route)
        page = ctx.new_page()
        def on_error(e):
            msg = str(e)[:200]
            if msg not in out["page_errors"] and len(out["page_errors"]) < 5: out["page_errors"].append(msg)
        page.on("pageerror", on_error)
        page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
        ctx.on("page", lambda pg: popups.append(pg.url[:200]) if pg != page else None)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        def on_resp(r):
            if is_own_origin(r.url, port) and not r.url.lower().startswith(("data:", "blob:", "about:")):
                q = r.request
                resp.append({"path": urlsplit(r.url).path or "/", "query": urlsplit(r.url).query, "status": r.status, "nav": q.is_navigation_request(),
                             "type": q.resource_type, "method": q.method})
        ctx.on("response", on_resp)                     # the context: a popup's answers are seen too
        waited_first = {}
        learned = {}
        def close_extra():
            for pg in list(ctx.pages):
                if pg != page:
                    try: pg.close()
                    except Exception: pass
        def settle(limit):
            t0 = time.time()
            while True:
                ms = int((time.time() - t0) * 1000)
                if page.evaluate(QUIET) >= LIM["quiet_ms"]: return ms, False
                if ms >= limit: return ms, True
                page.wait_for_timeout(100)
        def load(path, first=False):
            m = len(ext)
            r = page.goto(base + path, wait_until="load", timeout=15000)
            if first:
                try: page.wait_for_load_state("networkidle", timeout=3000)
                except Exception: pass
            ms, capped = settle(LIM["settle_max_ms"] if first else LIM["settle_fresh_ms"])
            for x in ext[m:]:
                if not any(y["url"] == x["url"] for y in out["blocked_on_load"]) and len(out["blocked_on_load"]) < 20:
                    out["blocked_on_load"].append({"page": path, "url": x["url"], "type": x["type"]})
                if x["type"] == "script":
                    blocked_scripts.setdefault(path, [])
                    host = urlsplit(x["url"]).hostname or x["url"][:60]
                    if host not in blocked_scripts[path] and len(blocked_scripts[path]) < 5: blocked_scripts[path].append(host)
            return (r.status if r is not None else None), ms, capped
        def enum_full():
            return page.evaluate(ENUM, LIM["max_enum"])
        def enum():
            return enum_full()["items"]
        def find(key, path):
            limit = min(LIM["settle_max_ms"], LIM["settle_fresh_ms"] + int(waited_first.get(path, 0) * 1.5))
            t0 = time.time()
            while True:
                for d in enum():
                    if d["key"] == key: return d
                if (time.time() - t0) * 1000 >= limit: return None
                page.wait_for_timeout(200)
        def is_toggle(d):
            hay = (d["text"] + " " + d["label"] + " " + d["id"]).lower()
            return d["tag"] != "a" and d["tag"] != "form" and (d["expanded"] is not None or bool(d["controls"]) or bool(re.search(MENU_WORDS, hay)))
        def click(d):
            if d["tag"] == "form":
                if page.evaluate(IN_FORM_SUBMIT, d["n"]):
                    page.locator('[data-omni-flow-submit="1"]').first.click(timeout=LIM["click_ms"])
                else:
                    page.evaluate(REQUEST_SUBMIT, d["n"])
            else:
                page.locator('[data-omni-flow="%d"]' % d["n"]).first.click(timeout=LIM["click_ms"])
        def scroll_stable():
            last, t0 = None, time.time()
            while time.time() - t0 < 1.5:
                now = page.evaluate(SCROLL_AT)
                if now == last: return
                last = now; page.wait_for_timeout(80)
        def gather(d, rec, before, mk, url0, text0):
            """Recompute what the click did, from the page and from the answers since the click. Idempotent."""
            rec["effects"], rec["unobserved"] = [], None
            scroll_stable()
            try:
                st = page.evaluate(STATE)
            except Exception:
                st = None
            new = resp[mk["resp"]:]
            rec["navs"] = [{"path": r["path"], "status": r["status"]} for r in new if r["nav"]][:3]
            fetches = [r for r in new if r["type"] in ("fetch", "xhr")]
            rec["failed_requests"] = [{"path": r["path"], "status": r["status"]} for r in fetches if r["status"] >= 400][:3]
            if any(r["status"] < 400 for r in fetches): rec["effects"].append("request")
            if st is not None:
                rec["prevented"], rec["submit_prevented"], rec["submitted"] = st["prevented"], st["submit_prevented"], st["submitted"]
                if st["novel"] > 0: rec["effects"].append("mutation")
                rec["noisy"] = bool(st["known"] or st["amb"])
                rec["page_changes_by_itself"] = st["known"] + st["amb"]
                if st["hash"] != st["hash0"]: rec["effects"].append("hash")
                if st["dy"] > 2: rec["effects"].append("scroll")
                rec["opens"] = st["opens"]
                if st["opens"]: rec["effects"].append("open")
                try:
                    page.wait_for_function(CTL_SETTLE, arg=d["n"], timeout=LIM["ctl_settle_ms"])
                except Exception as exc:        # said, never silent: the menu is then measured where it is now (a timeout: still moving)
                    rec["ctl_settle_error"] = type(exc).__name__
                try:
                    after = page.evaluate(ELSTATE, d["n"])
                except Exception:
                    after = None
                if before and after and (before["expanded"] != after["expanded"] or before["ctl_shown"] != after["ctl_shown"]):
                    rec["effects"].append("toggle")
                if after: rec["ctl_exists"] = after["ctl_exists"]
                if after: rec["menu_box"], rec["expanded_after"] = after.get("box"), after.get("expanded")
            else:
                try: page.wait_for_load_state("load", timeout=3000)
                except Exception: pass
                now = urlsplit(page.url)
                was = urlsplit(url0)
                try: text1 = page.evaluate(TEXT, LIM["max_text"])
                except Exception: text1 = None
                moved = now.path != was.path or now.query != was.query
                changed = text1 is not None and text1 != text0
                if ext[mk["ext"]:]:
                    pass                       # it tried to leave the product: said below as "external", which is an observation
                elif now.path != was.path:
                    rec["effects"].append("navigation")
                elif not rec["navs"] and not moved:
                    rec["unobserved"] = "the page state could not be read after the click, and no navigation was seen"
                elif changed:
                    rec["effects"].append("navigation")
                else:
                    rec["effects"].append("reload")
            if ext[mk["ext"]:]:
                rec["effects"].append("external"); rec["ext"] = [x["url"] for x in ext[mk["ext"]:]][:3]
            if len(dialogs) > mk["dlg"]: rec["effects"].append("dialog")
            if len(popups) > mk["pop"]: rec["effects"].append("popup")
            if len(downloads) > mk["dl"]: rec["effects"].append("download")
        def act(path, key, via):
            close_extra()
            rec = {"page": path, "key": key, "via": via, "effects": [], "navs": [], "ext": [], "opens": []}
            status, _ms, _cap = load(path)
            if status is not None and status >= 400:
                rec["gone"] = "the page answered %s on a fresh load" % status; return rec
            if via:
                v = find(via, path)
                if v is None:
                    rec["gone"] = "the menu button was not found on a fresh load"; return rec
                try:
                    click(v); page.wait_for_timeout(LIM["settle_ms"])
                except Exception as e:
                    rec["gone"] = "the menu button could not be pressed: " + str(e)[:120]; return rec
            d = find(key, path)
            if d is None:
                rec["gone"] = "the element was not found on a fresh load"; return rec
            rec.update({k: d[k] for k in ("tag", "text", "href", "id", "label", "expanded", "controls", "same_origin", "target",
                                          "download", "action", "method", "anchor", "nth")})
            rec["toggle"] = is_toggle(d)
            rec["ext_scripts"] = list(blocked_scripts.get(path, []))
            before = page.evaluate(ELSTATE, d["n"])
            if d["anchor"]:
                rec["anchor_state"] = page.evaluate(ANCHOR, d["anchor"])
            if d["tag"] == "form":
                f = page.evaluate(FILL, d["n"])
                rec["filled"], rec["valid"] = f["filled"], f["valid"]
                if f["valid"] is False:
                    rec["gone"] = "the form could not be filled in a way its own rules accept"; return rec
            page.evaluate(SCROLL_TO, d["n"])               # the probe's own scrolling happens BEFORE the baseline
            scroll_stable()
            page.evaluate(RECORD, {"n": d["n"], "known": learned.get(path, []),
                                   "protocol": d["tag"] == "a" and bool(re.match(r"^(?:tel|mailto|sms|callto|whatsapp):", d["href"] or "", re.I))})
            page.wait_for_timeout(LIM["settle_ms"])        # the watch before the click is as long as the window after it
            page.evaluate(PHASE_CLICK)
            mk = {"resp": len(resp), "ext": len(ext), "dlg": len(dialogs), "pop": len(popups), "dl": len(downloads)}
            url0 = page.url.split("#")[0]
            text0 = page.evaluate(TEXT, LIM["max_text"])
            t_click = time.time()
            try:
                click(d)
            except Exception as e:
                rec["unclickable"] = str(e).split("\n")[0][:160]
                rec["covered"] = "intercepts pointer events" in str(e)       # only an overlay is the page's fault
            page.wait_for_timeout(LIM["settle_ms"])
            gather(d, rec, before, mk, url0, text0)
            while not rec["effects"] and not rec.get("unclickable") and (time.time() - t_click) * 1000 < LIM["slow_ms"]:
                page.wait_for_timeout(150)                 # a slow handler: wait, up to the stated bound
                gather(d, rec, before, mk, url0, text0)
            rec["waited_ms"] = int((time.time() - t_click) * 1000)
            if rec["toggle"] and rec["effects"] and not rec.get("unclickable"):
                try:
                    full = enum_full()
                    rec["revealed"] = [x for x in full["items"] if x["tag"] != "form"][:LIM["max_enum"]]
                    rec["revealed_cut"] = len([x for x in full["skipped"] if x["why"] == "cap"])
                except Exception:
                    rec["revealed"] = []
            return rec
        def walk_page(path, queue_all):
            """Load, wait for the first action, learn what the page does by itself, list its actions into queue_all."""
            status, ms, capped = load(path, first=True)
            if status is not None and status >= 400:
                out["left_out"].append({"page": path, "why": "the page answered %s (a link to it is judged as a link)" % status}); return False
            t0 = time.time()
            full = enum_full()
            while not full["items"] and (time.time() - t0) * 1000 < LIM["settle_max_ms"]:
                page.wait_for_timeout(200); full = enum_full()
            waited = int((time.time() - t0) * 1000)
            waited_first[path] = waited
            if full["items"]: ms2, capped2 = settle(LIM["settle_max_ms"]); ms += ms2; capped = capped or capped2
            page.evaluate(LEARN_START); page.wait_for_timeout(LIM["learn_ms"])
            learned[path] = page.evaluate(LEARN_READ)
            full = enum_full()
            items = full["items"]
            out["enumerated"] += len(items)
            out["pages"].append({"page": path, "enumerated": len(items), "waited_for_actions_ms": waited, "settle_ms": ms,
                                 "settle_capped": capped, "changes_by_itself": len(learned[path])})
            for s in full["skipped"]:
                if s["why"] == "disabled":
                    out["not_clicked"].append({"page": path, "tag": s["tag"], "text": s["text"][:60], "why": "disabled: a state of the page, not clicked"})
                else:
                    out["not_run"].append({"key": "%s \"%s\"" % (s["tag"], s["text"][:60]), "page": path,
                                           "why": "more than %d elements on the page: this one was not clicked" % LIM["max_enum"]})
            links = page.evaluate(LINKS)
            for h in links:
                if h not in out["links"] and len(out["links"]) < 600: out["links"].append(h)
            if len(out["text"]) < LIM["max_text"]:
                out["text"] = (out["text"] + " " + page.evaluate(TEXT, LIM["max_text"]))[:LIM["max_text"]].strip()
            for d in items:
                queue_all.append({"path": path, "key": d["key"], "via": None, "label": "%s \"%s\"" % (d["tag"], d["text"][:60])})
            return links
        queue = []
        known = set()
        fails = 0
        try:
            home_links = walk_page("/", queue)
            for it in queue: known.add((it["path"], it["key"]))
            todo = []
            for h in home_links or []:
                if re.match(r"^(?:#|mailto:|tel:|sms:|javascript:|whatsapp:|data:)", h or "", re.I): continue
                full_url = urljoin(base + "/", h)
                if not is_own_origin(full_url, port): continue
                pth = urlsplit(full_url).path or "/"
                if pth == "/" or FILE_EXT.search(pth) or pth in todo: continue
                todo.append(pth)
            for pth in todo[LIM["max_pages"] - 1:]:
                out["left_out"].append({"page": pth, "why": "more than %d pages: this one was not walked" % LIM["max_pages"]})
            todo = todo[:LIM["max_pages"] - 1]
            while True:
                while queue and len(out["actions"]) < LIM["max_actions"] and time.time() - START < LIM["wall_s"]:
                    it = queue.pop(0)
                    try:
                        rec = act(it["path"], it["key"], it["via"]); fails = 0
                    except Exception as e:
                        fails += 1
                        rec = {"page": it["path"], "key": it["key"], "via": it["via"], "effects": [], "navs": [], "ext": [], "opens": [],
                               "gone": "the probe failed on this action: " + str(e)[:140], "tag": it["label"].split(" ")[0], "text": it["label"]}
                        if fails >= 3:
                            out["errors"].append("probe: stopped after 3 failures in a row: " + str(e)[:200])
                            out["actions"].append(rec)
                            break
                    revealed = rec.pop("revealed", [])
                    cut = rec.pop("revealed_cut", 0)
                    if cut:
                        out["not_run"].append({"key": "elements revealed by %s" % it["label"], "page": it["path"],
                                               "why": "%d revealed elements were beyond the %d-element cap: not clicked" % (cut, LIM["max_enum"])})
                    for x in revealed:
                        k2 = (it["path"], x["key"])
                        if k2 not in known and len(known) < LIM["max_enum"] * 2 * LIM["max_pages"]:
                            known.add(k2); queue.append({"path": it["path"], "key": x["key"], "via": it["key"], "label": "%s \"%s\"" % (x["tag"], x["text"][:60])})
                        elif k2 not in known:
                            out["not_run"].append({"key": "%s \"%s\"" % (x["tag"], x["text"][:60]), "page": it["path"], "why": "beyond the cap of revealed elements: not clicked"})
                    out["actions"].append(rec)
                if fails >= 3 or len(out["actions"]) >= LIM["max_actions"] or time.time() - START >= LIM["wall_s"] or not todo:
                    break
                pth = todo.pop(0)
                try:
                    walk_page(pth, queue)
                except Exception as e:
                    out["left_out"].append({"page": pth, "why": "the page could not be walked: " + str(e)[:120]})
                for it in queue: known.add((it["path"], it["key"]))
            for pth in todo:
                out["left_out"].append({"page": pth, "why": "the action limit or the time limit was reached before this page"})
        except Exception as e:
            out["errors"].append("probe: " + str(e)[:300])
        for it in queue:
            out["not_run"].append({"key": it["label"], "page": it["path"], "via": it["via"],
                                   "why": "the probe stopped" if fails >= 3 else "the action limit or the time limit was reached"})
        out["blocked_scripts"] = blocked_scripts
        try: b.close()
        except Exception: pass
_stop_server()                                           # the group, so a server that forked leaves nothing behind
def emit(o):
    if len(o["not_run"]) > LIM["max_not_run"]:
        o["not_run_total"] = len(o["not_run"]); o["not_run"] = o["not_run"][:LIM["max_not_run"]]
    o["links"] = [h[:200] for h in o["links"]][:300]
    o["text"] = o["text"][:LIM["max_text"]]
    line = "CLICK-FLOW " + json.dumps(o, ensure_ascii=False)
    if len(line) > LIM["max_output"]:                   # said, never a silently lost prefix
        o["truncated"] = "the measurement was %d characters; text, links and listed items were cut" % len(line)
        o["text"] = o["text"][:2000]; o["links"] = o["links"][:60]; o["not_run"] = o["not_run"][:10]
        o["blocked_on_load"] = o["blocked_on_load"][:5]; o["not_clicked"] = o["not_clicked"][:10]; o["left_out"] = o["left_out"][:10]
        o["actions"] = [{k: (v[:3] if isinstance(v, list) else v) for k, v in a.items() if k not in ("anchor_state",)} for a in o["actions"]]
        line = "CLICK-FLOW " + json.dumps(o, ensure_ascii=False)
    if len(line) > LIM["max_output"]:
        line = "CLICK-FLOW-TOO-LARGE %d" % len(line)
    print(line)
emit(out)
'''


def _probe_source() -> str:
    """The probe with its limits, its viewports and the origin rule filled in. Built at the call, so a test can narrow them."""
    return (_PROBE.replace('#OWN#', inspect.getsource(is_own_origin))
            .replace('#VIEWPORTS#', repr({k: list(v) for k, v in VIEWPORTS.items()}))
            .replace('#LIMITS#', repr(dict(LIMITS))))


def parse(stdout: str) -> dict | None:
    """The probe's one measurement line, or None when the line is missing or malformed."""
    for line in reversed(str(stdout or '').splitlines()):
        if line.startswith('CLICK-FLOW '):
            try:
                data = json.loads(line[len('CLICK-FLOW '):])
            except ValueError:
                return None
            ok = (isinstance(data, dict) and 'viewport' in data and isinstance(data.get('actions'), list)
                  and isinstance(data.get('links'), list) and isinstance(data.get('not_run'), list))
            return data if ok else None
    return None


# ---- the approved facts: the only addresses a contact link may point at ----------------------------------------------
_WHATSAPP_WORDS = re.compile(r'וואטסאפ|ווטסאפ|וואצאפ|واتساب|whats\s?app', re.I)
_WA_HOST = re.compile(r'^(?:https?://)?(?:wa\.me|api\.whatsapp\.com|web\.whatsapp\.com|wa\.link|chat\.whatsapp\.com)', re.I)
_SHORT_TOKEN = 3
_NO_WHATSAPP = re.compile(r'(?<!\w)ו?(?:בלי|ללא|אין|לא|without|no|not|بدون|بلا|لا)\s+(?:\S+\s+){0,2}$', re.I)


def asks_for_whatsapp(prompt: str) -> bool:
    """True when the request asks for WhatsApp: a mention of it that is not negated ("בלי וואטסאפ", "no WhatsApp")."""
    text = prompt or ''
    for m in _WHATSAPP_WORDS.finditer(text):
        before = re.split(r'[.!?;\n]', text[max(0, m.start() - 30):m.start()])[-1]
        if not _NO_WHATSAPP.search(before):
            return True
    return False


class Facts:
    """The approved request's phones, e-mails and whether it names WhatsApp, read once from the fact canon."""

    def __init__(self, prompt: str):
        from .fact_canon import build_canon
        canon = build_canon(prompt or '')
        self.phones = {f.value: f.source_ref for f in canon.facts if f.key == 'phone'}
        self.emails = {f.value: f.source_ref for f in canon.facts if f.key == 'email'}
        self.whatsapp = asks_for_whatsapp(prompt or '')
        self.hash = canon.hash

    def to_dict(self) -> dict:
        return {'phones': sorted(self.phones), 'emails': sorted(self.emails), 'whatsapp': self.whatsapp,
                'canon_hash': self.hash}


def phone_of(raw: str) -> str | None:
    """E.164 of a phone as a link writes it (digits, +, dashes), or None."""
    from .fact_canon import parse_phone
    digits = re.sub(r'[^\d+]', '', unquote(raw or ''))
    result = parse_phone(digits) if digits else None
    return result.e164 if result is not None and result.ok else None


def contact_of(href: str) -> tuple[str, str | None] | None:
    """(kind, value) of a contact address: ('tel', e164|None), ('mail', address), ('wa', e164|None), or None for a link
    that is not a contact address. A value None is an address that names no phone (a WhatsApp group or message link)."""
    h = (href or '').strip()
    low = h.lower()
    if low.startswith('tel:'):
        return 'tel', phone_of(h[4:].split(';')[0])
    if low.startswith('mailto:'):
        return 'mail', unquote(h[7:].split('?')[0]).strip().lower()
    if low.startswith('whatsapp:') or _WA_HOST.match(h):
        m = re.search(r'[?&]phone=([^&#]+)', h) or re.match(r'^(?:https?://)?wa\.me/(\+?[\d\-]+)', h, re.I)
        return 'wa', (phone_of(m.group(1)) if m else None)
    return None


# ---- judging: pure, no browser ---------------------------------------------------------------------------------------
_FIX = {
    'FLOW_DEAD_BUTTON': 'Give every button a handler that changes something the visitor can see (a message, a section, '
                        'a page) or make it a link; remove a button that has nothing to do.',
    'FLOW_DEAD_LINK': 'Point every link at a real address: an #id that exists, a page of the product, or a tel:, '
                      'mailto: or WhatsApp address from the approved facts. Never href="#" or javascript:void(0).',
    'FLOW_ANCHOR_MISSING': 'Give the section the id the link names (<section id="...">), or change the link to the id '
                           'the section really has; the target must be visible.',
    'FLOW_LINK_BROKEN': 'Create the page the link opens, or change the link to a page that exists.',
    'FLOW_FORM_NO_ACTION': 'Give the form an action that answers, or a submit handler that sends the data and shows '
                           'the visitor the result (or opens WhatsApp, mail or a call with the approved address).',
    'FLOW_MENU_DEAD': 'The menu button must show the menu: toggle the menu element it names with aria-controls, and set '
                      'aria-expanded to match.',
    'FLOW_CONTACT_MISMATCH': 'Use only the phone numbers and e-mail addresses the customer gave, exactly: tel:+972..., '
                             'mailto:..., https://wa.me/972... with the same number.',
    'FLOW_CONTACT_MISSING': 'Add the link the customer asked for: tel: for each approved phone, a WhatsApp link when '
                            'the request names WhatsApp, a mailto: link for an e-mail the page shows.',
    'FLOW_PAGE_ERROR': 'Fix the error the page raises when it opens (the message is in the finding): a name that is not '
                       'defined, a script that runs before the element it uses exists, a call on something empty.',
}


def _finding(code, viewport, where, why, source, tokens):
    return {'code': code, 'viewport': viewport, 'where': where[:120], 'why': why[:300], 'source': source[:200],
            'tokens': [t for t in tokens if t][:4]}


def _label(r: dict) -> str:
    return (r.get('text') or r.get('label') or r.get('id') or r.get('href') or r.get('tag') or '?')[:60]


def _ordinal(r: dict) -> str:
    n = r.get('nth')
    return f' #{n}' if isinstance(n, int) and n > 1 else ''          # a second button with the same words is its own action


def _did_something(r: dict) -> bool:
    return bool(r.get('effects'))


_PAGE_CHANGES = ('mutation', 'toggle', 'request', 'open', 'dialog', 'popup', 'download')


def _route_worked(r: dict) -> bool:
    """A hash that changed together with the page is a route the page handles (#/menu), not an anchor."""
    eff = r.get('effects') or []
    return 'hash' in eff and any(e in eff for e in _PAGE_CHANGES)


def _left_the_product(r: dict) -> bool:
    """The only thing the click did was to try to leave the product (and the request was aborted)."""
    eff = set(r.get('effects') or [])
    return bool(r.get('ext')) and not (eff & {'mutation', 'hash', 'scroll', 'toggle', 'request', 'open', 'dialog', 'download'})


def _failed_request_note(r: dict) -> str:
    bad = r.get('failed_requests') or []
    return f'; its request to {bad[0]["path"]} answered {bad[0]["status"]}' if bad else ''


def judge_action(r: dict, facts: Facts, viewport: str) -> dict:
    """One clicked action -> {'status': 'pass'|'fail'|'not_run'|'external', 'finding'|'why'}. Pure. `external`: the click
    only tried to leave the product and the request was aborted: the address was not followed, so it is not a pass."""
    out = _judge_action(r, facts, viewport)
    contact = (r.get('tag') == 'a' and contact_of((r.get('href') or '').strip()) is not None) or (
        r.get('tag') == 'form' and contact_of((r.get('action') or '').strip()) is not None)
    if out['status'] == 'pass' and not contact and _left_the_product(r):
        return {'status': 'external', 'why': 'external, not followed: ' + str((r.get('ext') or [''])[0])[:120]}
    return out


MENU_NAME = re.compile(r'(?:menu|nav|burger|hamburger|תפריט|ניווט)', re.I)     # the probe's MENU_WORDS: a button that names a menu


def menu_off_screen(r: dict, *, mobile: bool = True) -> str | None:
    """Why an opened menu is not open for the visitor (2026-12-25, the restaurant audit): it is "shown" (display, size) but less than
    MENU_INSIDE of it is on the screen, or, on a phone's width (`mobile`), it is a side drawer of a right-to-left page that is not at the window's
    right edge. Only a button that names a menu (its words, label, id or the id it controls: MENU_NAME) is judged: a disclosure ("show more",
    an FAQ answer) opens where it opens, often below the screen (review of 2026-12-25). None: it is where it should be, it is no menu, or it was
    not measured (a menu that closed, or a page that gave no box)."""
    box = r.get('menu_box')
    if not isinstance(box, dict) or r.get('expanded_after') != 'true':
        return None
    if not MENU_NAME.search(' '.join(str(r.get(k) or '') for k in ('text', 'label', 'id', 'controls'))):
        return None
    inside = box.get('inside') or 0
    if inside < MENU_INSIDE:
        return f'the menu opened, but only {round(inside * 100)}% of it is on the screen'
    side = box.get('height', 0) >= 0.6 * box.get('vh', 0) and box.get('width', 0) < 0.9 * box.get('vw', 0)
    if mobile and box.get('rtl') and side and abs(box.get('vw', 0) - box.get('right', 0)) > MENU_EDGE_PX:
        return 'the menu opened as a side drawer away from the right edge of a right-to-left page'
    return None


def _judge_action(r: dict, facts: Facts, viewport: str) -> dict:
    tag, href = r.get('tag'), (r.get('href') or '').strip()
    label = _label(r)
    where = f"{tag} \"{label}\"{_ordinal(r)}" + (f" ({href})" if href else '')
    source = f'{tag} "{label}" on the {viewport} page'
    toks = [label, href]

    def fail(code, why, tokens=toks):
        return {'status': 'fail', 'finding': _finding(code, viewport, where, why, source, tokens)}

    def dead(code, why):
        """An action that did nothing. On a page that lost an external script to this check's blocking, that is not a
        verdict: the handler may be in the script."""
        if r.get('ext_scripts'):
            return {'status': 'not_run', 'why': 'nothing changed, and the page loads an address outside the product ('
                    + ', '.join(str(h) for h in r['ext_scripts'][:2]) + ') that this check blocks: the action may depend on it'}
        return fail(code, why)

    if r.get('gone'):
        return {'status': 'not_run', 'why': r['gone']}
    if r.get('unobserved'):
        return {'status': 'not_run', 'why': str(r['unobserved'])}
    if r.get('noisy') and not _did_something(r):
        return {'status': 'not_run', 'why': 'the page changes by itself while watched; the click could not be told apart'}
    if r.get('unclickable') and not r.get('covered') and not _did_something(r):
        return {'status': 'not_run', 'why': 'the probe could not press it, and nothing covers it: ' + str(r['unclickable'])[:120]}
    covered = r.get('unclickable') if r.get('covered') else None
    note = _failed_request_note(r)
    if tag == 'form':
        return _judge_form(r, facts, fail, dead)
    if tag == 'a':
        if href.lower().startswith(('javascript:',)) or href in ('', '#'):
            if covered or not (set(r.get('effects') or []) - {'scroll'}):      # "#" scrolls to the top: that is not its handler
                return dead('FLOW_DEAD_LINK', f'the link {href or "(empty)"!r} was clicked and nothing changed' +
                            (f' ({covered})' if covered else ''))
            return {'status': 'pass'}
        contact = contact_of(href)
        if contact is not None:
            return _judge_contact(r, contact, facts, fail)
        if r.get('anchor'):
            state = r.get('anchor_state') or {}
            if not state.get('exists') and not _route_worked(r):
                return fail('FLOW_ANCHOR_MISSING', f'the link points to #{r["anchor"]}, and nothing on the page has that name',
                            toks + [r['anchor']])
            if state.get('exists') and not state.get('visible') and not _route_worked(r):
                return fail('FLOW_ANCHOR_MISSING', f'the link points to #{r["anchor"]}, which is hidden', toks + [r['anchor']])
            if covered or (r.get('prevented') and not _did_something(r)):
                return dead('FLOW_DEAD_LINK', f'the link to #{r["anchor"]} was clicked and nothing moved')
            return {'status': 'pass'}
        if covered:
            return dead('FLOW_DEAD_LINK', f'the link could not be clicked: {covered}')
        bad = [n for n in r.get('navs') or [] if n.get('status', 0) >= 400]
        if bad:
            return fail('FLOW_LINK_BROKEN', f'the link opened {bad[0]["path"]}, which answered {bad[0]["status"]}')
        if not _did_something(r):
            return dead('FLOW_DEAD_LINK', 'the link was clicked and nothing happened' + note)
        return {'status': 'pass'}
    # buttons and everything else that can be pressed
    if r.get('toggle'):
        if r.get('ctl_exists') is False:
            return fail('FLOW_MENU_DEAD', f'the menu button names #{r.get("controls")} (aria-controls), and nothing has that id',
                        toks + [r.get('controls') or ''])
        if covered or not _did_something(r):
            return dead('FLOW_MENU_DEAD', 'the menu button was pressed and no menu opened or closed' +
                        (f' ({covered})' if covered else '') + note)
        off = menu_off_screen(r, mobile=viewport in VIEWPORTS and bool(VIEWPORTS[viewport][2]))      # an unknown width: no side rule
        if off:
            return fail('FLOW_MENU_DEAD', off, toks + [r.get('controls') or ''])
        return {'status': 'pass'}
    if covered or not _did_something(r):
        return dead('FLOW_DEAD_BUTTON', 'the button was pressed and nothing changed' + (f' ({covered})' if covered else '') + note)
    return {'status': 'pass'}


def _judge_contact(r, contact, facts: Facts, fail) -> dict:
    kind, value = contact
    href = r.get('href') or ''
    if kind == 'tel' or kind == 'wa':
        if value is None:
            if kind == 'wa':
                return {'status': 'not_run', 'why': 'a WhatsApp link that names no phone cannot be compared with the approved facts'}
            return fail('FLOW_CONTACT_MISMATCH', f'{href} is not a phone number', [href])
        if value not in facts.phones:
            have = ', '.join(sorted(facts.phones)) or 'none'
            return fail('FLOW_CONTACT_MISMATCH', f'{href} reaches {value}, which is not one of the approved phones ({have})',
                        [value, re.sub(r'\D', '', value)])
    else:
        if value not in facts.emails:
            have = ', '.join(sorted(facts.emails)) or 'none'
            return fail('FLOW_CONTACT_MISMATCH', f'{href} writes to {value}, which is not one of the approved addresses ({have})', [value])
    if r.get('unclickable') or (r.get('prevented') and not _did_something(r)):
        return fail('FLOW_DEAD_LINK', f'{href} was clicked and the page cancelled it')
    return {'status': 'pass'}


def _judge_form(r, facts: Facts, fail, dead) -> dict:
    action = (r.get('action') or '').strip()
    contact = contact_of(action) if action else None
    if contact is not None:
        return _judge_contact({**r, 'href': action}, contact, facts, fail)
    if r.get('unclickable'):
        return dead('FLOW_FORM_NO_ACTION', f'the send button could not be pressed: {r["unclickable"]}')
    real = [e for e in r.get('effects') or [] if e != 'reload']
    bad = [n for n in r.get('navs') or [] if n.get('status', 0) >= 400]
    if bad:
        return fail('FLOW_FORM_NO_ACTION', f'sending the form opened {bad[0]["path"]}, which answered {bad[0]["status"]}')
    if not real:
        return dead('FLOW_FORM_NO_ACTION', 'the form was filled and sent, and ' + (
            'the page only reloaded' if 'reload' in (r.get('effects') or []) else 'nothing happened') + _failed_request_note(r))
    return {'status': 'pass'}


def judge_facts(facts: Facts, links: list[str], text: str) -> list[dict]:
    """The promises of the approved request itself, checked against every link of the page (a hidden menu's too)."""
    out = []
    contacts = [c for c in (contact_of(h) for h in links) if c is not None]
    dialled = {v for k, v in contacts if k == 'tel'}
    chats = {v for k, v in contacts if k == 'wa'}
    mails = {v for k, v in contacts if k == 'mail'}
    page = (text or '').lower()
    for phone, ref in sorted(facts.phones.items()):
        if phone in dialled:
            out.append({'status': 'pass', 'promise': f'call:{phone}', 'source': ref})
        else:
            out.append({'status': 'fail', 'promise': f'call:{phone}', 'source': ref, 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', f'phone {phone}', f'the approved phone {ref!r} has no link that dials it',
                f'the customer wrote {ref!r}', [phone, re.sub(r'\D', '', phone)])})
    if facts.whatsapp:
        if not facts.phones:
            out.append({'status': 'not_run', 'promise': 'whatsapp', 'why': 'the request names WhatsApp and gives no phone'})
        elif chats & set(facts.phones):
            out.append({'status': 'pass', 'promise': 'whatsapp', 'source': 'the request names WhatsApp'})
        else:
            ref = next(iter(sorted(facts.phones.values())))
            out.append({'status': 'fail', 'promise': 'whatsapp', 'source': 'the request names WhatsApp', 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', 'WhatsApp', 'the request names WhatsApp, and no link opens a WhatsApp chat '
                f'with an approved phone ({ref!r})', 'the customer asked for WhatsApp', [ref, 'whatsapp', 'וואטסאפ'])})
    for mail, ref in sorted(facts.emails.items()):
        if mail not in page:
            continue                                 # an address the page does not show is not a promise this gate keeps
        if mail in mails:
            out.append({'status': 'pass', 'promise': f'mail:{mail}', 'source': ref})
        else:
            out.append({'status': 'fail', 'promise': f'mail:{mail}', 'source': ref, 'finding': _finding(
                'FLOW_CONTACT_MISSING', 'page', f'e-mail {mail}', f'the page shows {mail} and no mailto: link writes to it',
                f'the customer wrote {ref!r}', [mail])})
    return out


def _norm(text: str) -> str:
    return re.sub(r'[\s\-–—.,:;()"\'`]+', ' ', str(text or '').lower()).strip()


def attribute(findings: list[dict], criteria) -> dict:
    """Warehouse 106: {criterion id: [finding index]} -- a finding belongs to a criterion only when the criterion's own
    text names something the finding is about (a token of at least 3 characters: its phone digits, address, label,
    anchor). {'unattributed': [...]} lists the findings no criterion names. Never all criteria for one finding."""
    pairs = []
    for c in criteria or ():
        cid, text = str(getattr(c, 'id', '') or ''), str(getattr(c, 'text', '') or '')
        if cid and text:
            pairs.append((cid, _norm(text), re.sub(r'\D', '', text)))
    out: dict[str, list[int]] = {}
    unattributed = []
    for i, f in enumerate(findings):
        hit = False
        for cid, norm, digits in pairs:
            for tok in f.get('tokens') or ():
                t = _norm(tok)
                d = re.sub(r'\D', '', str(tok))
                if (len(t) >= _SHORT_TOKEN and t in norm) or (len(d) >= 7 and d[-9:] in digits):
                    out.setdefault(cid, []).append(i)
                    hit = True
                    break
        if not hit:
            unattributed.append(i)
    out['unattributed'] = unattributed
    return out


def _action_id(v: str, r: dict) -> str:
    page = r.get('page') or '/'
    return f"{v}:{'' if page == '/' else page + ':'}{r.get('tag')}:{_label(r)}{_ordinal(r)}:{r.get('href') or ''}"


def judge(measurements: dict[str, dict], facts: Facts) -> dict:
    """{'status': pass|partial|fail|NOT_RUN, 'findings', 'promises', 'not_run', 'counts', ...} from the viewports'
    measurements ({viewport: parsed probe output}). A viewport whose server did not start is NOT_RUN; if none ran, or
    nothing was clicked, the gate is NOT_RUN with its reason: a page where nothing was observed is never a pass."""
    promises, findings, not_run, seen = [], [], [], set()
    external, not_clicked = [], []
    acted_pass = 0                       # clicked actions that passed: a promise read from the links alone is not one of them
    ran = {v: m for v, m in measurements.items() if m.get('started')}
    for v, m in measurements.items():
        if not m.get('started'):
            said = '; '.join(str(e)[:160] for e in (m.get('errors') or [])[:2])
            not_run.append({'viewport': v, 'promise': '*', 'why': 'the server did not answer' + (f' ({said})' if said else '')})
    for v, m in ran.items():
        for e in (m.get('errors') or [])[:2]:                          # the PROBE's own failures
            not_run.append({'viewport': v, 'promise': '*', 'why': 'the probe stopped: ' + str(e)[:160]})
        blocked = sorted({h for hosts in (m.get('blocked_scripts') or {}).values() for h in hosts})
        for e in (m.get('page_errors') or [])[:3]:                     # the PAGE's own errors: about the product
            if blocked:
                not_run.append({'viewport': v, 'promise': 'page error', 'why': f'the page raised "{str(e)[:100]}" and loads an '
                                f'address outside the product ({", ".join(blocked[:2])}) that this check blocks: the error may come from it'})
                continue
            f = _finding('FLOW_PAGE_ERROR', v, 'page script: ' + str(e)[:60], f'the page raised an error: {str(e)[:200]}',
                         f'the {v} page', [])
            promises.append({'promise': f'{v}:page error:{str(e)[:40]}', 'status': 'fail', 'code': f['code']})
            if (f['code'], f['where']) not in seen:
                seen.add((f['code'], f['where']))
                findings.append(f)
        if not m['actions']:
            not_run.append({'viewport': v, 'promise': '*', 'why': 'no button, link or form was found on the page (waited up to '
                            f'{m.get("settle_limit_ms", "?")} ms for one): nothing was clicked'})
        for r in m['actions']:
            result = judge_action(r, facts, v)
            pid = _action_id(v, r)
            if result['status'] == 'pass':
                acted_pass += 1
                promises.append({'promise': pid, 'status': 'pass', 'effects': r.get('effects', [])[:6]})
            elif result['status'] == 'external':
                promises.append({'promise': pid, 'status': 'external'})
                external.append({'viewport': v, 'page': r.get('page') or '/', 'action': _label(r), 'to': result['why'][-120:]})
            elif result['status'] == 'not_run':
                not_run.append({'viewport': v, 'promise': pid, 'why': result['why']})
                promises.append({'promise': pid, 'status': 'not_run'})
            else:
                f = result['finding']
                promises.append({'promise': pid, 'status': 'fail', 'code': f['code']})
                key = (f['code'], f['where'])
                if key not in seen:                         # the same fault at both widths is one finding
                    seen.add(key)
                    findings.append(f)
        for n in m['not_run']:
            not_run.append({'viewport': v, 'promise': (str(n.get('page') or '/') + ' ' + str(n.get('key')))[:80], 'why': n.get('why')})
        if int(m.get('not_run_total') or 0) > len(m['not_run']):
            not_run.append({'viewport': v, 'promise': '*', 'why': f"{int(m['not_run_total']) - len(m['not_run'])} more actions were not "
                            f"run and are not listed (the probe lists {len(m['not_run'])})"})
        if m.get('truncated'):
            not_run.append({'viewport': v, 'promise': '*', 'why': str(m['truncated'])[:160]})
        for n in m.get('left_out') or []:
            not_run.append({'viewport': v, 'promise': 'page ' + str(n.get('page')), 'why': n.get('why')})
        not_clicked.extend({'viewport': v, **n} for n in (m.get('not_clicked') or [])[:20])
    if ran:
        links = [h for m in ran.values() for h in m['links']]
        text = ' '.join(m.get('text', '') for m in ran.values())
        for p in judge_facts(facts, links, text):
            promises.append({k: p[k] for k in ('promise', 'status') if k in p} | ({'code': p['finding']['code']} if 'finding' in p else {}))
            if p['status'] == 'fail':
                findings.append(p['finding'])
            elif p['status'] == 'not_run':
                not_run.append({'viewport': 'page', 'promise': p['promise'], 'why': p['why']})
    judged = acted_pass > 0
    reason = None
    if not ran:
        status = 'NOT_RUN'
    elif findings:
        status = 'fail'
    elif not judged:                       # nothing was seen to work: not a pass (a page with no action, only external links)
        status = 'NOT_RUN'
        said = [str(n.get('why')) for n in not_run[:2]] + (
            [f'{len(external)} address(es) outside the product were not followed'] if external else [])
        reason = 'nothing was clicked and judged: ' + '; '.join(said)
    elif not_run:
        status = 'partial'
    else:
        status = 'pass'
    out = {'status': status, 'findings': findings[:MAX_FINDINGS], 'findings_total': len(findings),
           'promises': promises[:200], 'not_run': not_run[:60], 'external_not_followed': external[:40],
           'not_clicked': not_clicked[:40],
           'counts': {s: sum(1 for p in promises if p['status'] == s) for s in ('pass', 'fail', 'not_run', 'external')}}
    if reason:
        out['reason'] = reason[:300]
    return out


# ---- the executor: the same runner as browser_probe and game_runtime -------------------------------------------------
def mode() -> str:
    from .skill_units import gate as G
    return G.mode(GATE)                    # block | warn | off; any other value raises (FLOW is in gate.CALIBRATING)


class ClickFlowExecutor:
    """warn: findings are recorded (last_check, the log, the build evidence) and the build goes on. block: one failure
    per code, written for the repair model. A check that could not run is NOT_RUN and never blocks."""

    def __init__(self, inner, mode_: str, facts: Facts, core=None):
        self._inner, self.mode, self.facts, self.last_check, self._core = inner, mode_, facts, None, core

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def _not_run(self, reason: str, report):
        self.last_check = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': reason[:300], 'facts': self.facts.to_dict()}
        _LOG.warning('GATE_NOT_RUN gate=%s mode=%s %s', GATE, self.mode, reason[:300])
        return report

    def check(self, *, repository, spec, report):
        from .autonomous_core import AcceptanceFailure
        from .preview_runtime import NotPreviewable, parse_preview_contract
        from .verification_verdict import reraise_control
        out_of_time = getattr(self._core, 'out_of_time', None)
        if callable(out_of_time) and out_of_time():           # two browser runs of up to 150 s each: not on a spent budget
            return self._not_run("the build's time budget is used up: the click-through was not started", report)
        time_left = getattr(self._core, 'time_left', None)    # the hard stop (1020 s) ends a build whatever it is doing
        if callable(time_left) and time_left() < MIN_SECONDS_LEFT:
            return self._not_run(f'less than {MIN_SECONDS_LEFT} s remain before the build\'s hard stop: the click-through '
                                 'was not started', report)
        try:
            contract = parse_preview_contract(repository)
        except NotPreviewable as exc:
            return self._not_run(f'no preview contract to start the product from: {exc}', report)
        run = getattr(self._inner, '_run', None)
        if not contract.runtime.startswith('python') or not callable(run):
            return self._not_run(f'no sandbox runtime to start {contract.runtime!r}', report)
        measured = {}
        for name in VIEWPORTS:                                       # bounded: two viewports
            try:
                staged, argv = staged_script(repository, 'click_flow', _probe_source(), name)
                result = run(staged, argv, f'click-flow-{name}', profile='browser')
            except Exception as exc:
                reraise_control(exc)
                return self._not_run(f'the click-through could not start ({name}): {type(exc).__name__}: {exc}', report)
            data = parse(result.get('stdout', ''))
            if data is None and 'CLICK-FLOW-TOO-LARGE' in str(result.get('stdout', '')):
                return self._not_run(f'the click-through measurement was too large to return ({name})', report)
            if data is None:
                return self._not_run(f'the click-through printed no measurement ({name})', report)
            measured[name] = data
        verdict = judge(measured, self.facts)
        verdict['attribution'] = attribute(verdict['findings'], getattr(spec, 'acceptance', ()))
        self.last_check = {**verdict, 'mode': self.mode, 'facts': self.facts.to_dict(),
                           'enumerated': {v: m.get('enumerated') for v, m in measured.items()},
                           'walk': {v: {'pages': (m.get('pages') or [])[:MAX_PAGES], 'left_out': (m.get('left_out') or [])[:10],
                                        'blocked_on_load': (m.get('blocked_on_load') or [])[:10],
                                        'not_clicked': len(m.get('not_clicked') or []), 'settle_limit_ms': m.get('settle_limit_ms')}
                                    for v, m in measured.items()}}
        _LOG.info('CLICK_FLOW mode=%s status=%s counts=%s findings=%s', self.mode, verdict['status'], verdict['counts'],
                  [(f['code'], f['where']) for f in verdict['findings']][:12])
        if verdict['status'] == 'NOT_RUN':
            _LOG.warning('GATE_NOT_RUN gate=%s mode=%s %s', GATE, self.mode, verdict.get('reason') or 'no viewport ran')
            return report
        if not verdict['findings'] or self.mode != 'block':
            return report
        by_code: dict[str, list[dict]] = {}
        for f in verdict['findings']:
            by_code.setdefault(f['code'], []).append(f)
        problems = tuple(AcceptanceFailure(
            ACCEPTANCE_PREFIX + code,
            f"{code}: {'; '.join(f['where'] + ': ' + f['why'] for f in fs[:3])}"
            f"{f' (and {len(fs) - 3} more)' if len(fs) > 3 else ''}. {_FIX[code]}")
            for code, fs in by_code.items())
        return replace(report, passed=False, failures=tuple(report.failures) + problems)


NOT_APPLICABLE = 'not_applicable'


def install(engine, *, prompt: str, applicable: bool | None = None) -> str:
    """Install FLOW on a build. Returns the gate's mode. The mode is written to the engine and said in the log on every
    build, OFF included (a gate switched off in silence is a forgotten gate; the owner, 2026-11-16).

    `applicable=False` (a canvas game, as for G-APPLE): the page has no link, anchor or form to click, and its touch and canvas
    buttons would all read as "does nothing" to a click-through of a site (review of #646, S-C). Nothing is installed and the
    mode in the evidence is `not_applicable`, so a game is never an input of FLOW's calibration. game_probe plays the game.
    Not given, `applicable` is what the worker wrote on the engine (`flow_applicable`); a build that says nothing is a site's."""
    core = getattr(engine, 'core', engine)
    if applicable is None:
        applicable = bool(getattr(core, 'flow_applicable', True))
    m = mode() if applicable else NOT_APPLICABLE        # a bad OMNI_GATE_FLOW still raises on an applicable build
    if not applicable:
        modes = dict(getattr(core, 'gate_modes', None) or {})
        modes[GATE] = m
        core.gate_modes = modes
        _LOG.info('GATE_NOT_APPLICABLE gate=%s: a game has no page actions to click; game_probe plays it', GATE)
        return m
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = m
    core.gate_modes = modes
    if m == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this build is NOT checked by %s', GATE, GATE, GATE)
        return m
    _LOG.info('GATE_ON gate=%s mode=%s', GATE, m)
    core.executor = core.click_flow_check = ClickFlowExecutor(core.executor, m, Facts(prompt), core)
    return m


def report(engine) -> dict:
    """For the build evidence ('click_flow'): the mode and the last check, bounded. None for `last` when it never ran."""
    core = getattr(engine, 'core', engine)
    modes = getattr(core, 'gate_modes', None)
    checker = getattr(core, 'click_flow_check', None)
    return {'gate': GATE, 'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'last': checker.last_check if isinstance(checker, ClickFlowExecutor) else None}
