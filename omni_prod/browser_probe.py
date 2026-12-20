"""Real-browser behaviour check of a generated web product (directive
2026-10-09 §11, §17: "a model review does not replace API, browser or visual
inspection").

Why: the founder's library site (v_f65e904334, 2026-10-08) passed unit tests,
HTTP acceptance probes and a code review, yet in a browser every status message
after the first one stayed hidden (`showBanner` left `style.display='none'`).
Only something that clicks like a user sees that.

`PROBE` runs inside the browser sandbox image (no network, read-only source,
headless Chromium driven by Playwright). It starts the product the way the
preview does, opens "/", and for each form fills plausible values by field
type and submits it -- twice, a few seconds apart, the way a person adds two
records. It reports, as JSON on stdout:

  page_error          an uncaught JavaScript exception (the page is broken)
  dead_form           submit produced no request and no visible change
  feedback_disappears the first submit revealed a message, the second
                      (also successful) neither revealed one nor changed the
                      words of a visible one: the user cannot tell whether
                      anything happened
  server_error        a same-origin request answered 5xx during the flow

These are blocking findings for repair (`BrowserFlowExecutor`). Nothing here
knows the product: it is generic, so it never encodes a demo prompt.
"""
from __future__ import annotations

import json
import time

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .sandbox_script import staged_script

def feedback_missing(first, second):
    """The second of two successful saves told the user nothing: the first revealed a message, the second neither
    revealed one nor changed the words of a visible one (production 2026-11-17, bld_d36b3b4e: a lead form that kept
    its success line and rewrote it per save was failed by the old rule, which only counted a revealed element).
    Pure and browser-free: PROBE runs this same source in the sandbox, and the unit tests run it here."""
    return bool(first["revealed"]) and bool(second["ok_write"]) and not second["revealed"] and not second.get("updated")


BROWSER_FAILURE_ID = 'BROWSER'
BROWSER_PROFILE = 'browser'

# Runs inside the sandbox. Kept free of omni_prod imports.
PROBE = r'''
import json, os, subprocess, sys, tempfile, time, urllib.request
from datetime import date, timedelta
c = json.load(open(".omni/project.json"))
port = int(c["port"])
scratch = (os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir())
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=scratch, PYTHONDONTWRITEBYTECODE="1")
srv_log = os.path.join(scratch, "omni_probe_server_%d.log" % port)
srv = subprocess.Popen(c["start"], env=env, stdout=open(srv_log, "wb"), stderr=subprocess.STDOUT)
phase = "start"
def crash(exc):
    """The probe died before it could report: say where, why and what the product's server said, on stderr, so the
    caller's log tail is never empty (CI 2026-11-29: BROWSER_UNVERIFIED with an empty tail, three PRs)."""
    try:
        tail = open(srv_log, "rb").read()[-400:].decode("utf-8", "replace")
    except Exception:
        tail = ""
    sys.stderr.write("OMNI_PROBE_CRASH phase=%s %s: %s | server_exit=%s | server_log_tail=%r\n"
                     % (phase, type(exc).__name__, str(exc)[:400], srv.poll(), tail))
    sys.stderr.flush()
base = "http://127.0.0.1:%d" % port
out = {"page_errors": [], "server_errors": [], "forms": [], "findings": []}
def finding(kind, message):
    out["findings"].append({"kind": kind, "message": message[:400]})
for _ in range(60):
    try:
        urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2); break
    except Exception:
        time.sleep(0.5)
from playwright.sync_api import sync_playwright
#FEEDBACK_MISSING#
VISIBLE = """() => { let n = 0; for (const el of document.querySelectorAll('body *')) {
  el.dataset.omniSeen = String(n++); } }"""
REVEALED = """(before) => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const id = el.dataset.omniSeen; const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    const text = (el.innerText || '').trim();
    if (vis && text && before.indexOf(id) >= 0 && !el.closest('table, ul, ol, form')) out.push(text.slice(0, 80));
  } return out; }"""
HIDDEN = """() => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || r.width === 0 || r.height === 0) out.push(el.dataset.omniSeen);
  } return out; }"""
# Production 2026-11-17 (bld_d36b3b4e, "148 doors"): a lead form whose success message STAYS on the page and is rewritten
# on every save ("... בדיקה 1 נשמרה", then "... בדיקה 2 נשמרה") was called "feedback_disappears" -- the check only
# counted an element that was hidden and then shown. A visible message whose words change after a successful save is
# feedback too. Short, leaf-like text outside lists, tables and the form itself; a hidden element never counts.
SNAP = """() => { const out = {};
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    if (vis && el.childElementCount <= 2 && !el.closest('table, ul, ol, form')) out[el.dataset.omniSeen] = (el.innerText || '').trim();
  } return out; }"""
UPDATED = """(before) => { const out = [];
  for (const el of document.querySelectorAll('[data-omni-seen]')) {
    const id = el.dataset.omniSeen; if (!(id in before)) continue;
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    const vis = s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0;
    const text = (el.innerText || '').trim();
    if (vis && text && text.length <= 200 && text !== before[id]) out.push(text.slice(0, 80));
  } return out; }"""
FILL = """(args) => { const [formIndex, round] = args; const f = document.forms[formIndex]; if (!f) return 0;
  const day = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  let filled = 0;
  for (const el of f.elements) {
    if (el.disabled || el.type === 'hidden' || el.type === 'submit' || el.type === 'button') continue;
    const key = ((el.name || '') + ' ' + (el.id || '') + ' ' + (el.placeholder || '')).toLowerCase();
    let v = null;
    if (el.tagName === 'SELECT') { const o = [...el.options].find(o => o.value && !o.disabled); if (o) v = o.value; }
    else if (el.type === 'checkbox' || el.type === 'radio') { if (el.required) { el.checked = true; filled++; } continue; }
    else if (el.type === 'number' || el.type === 'range') { const lo = el.min !== '' ? Number(el.min) : 1; const hi = el.max !== '' ? Number(el.max) : lo + 10;
      v = String(Math.min(hi, Math.max(lo, lo + 1 + round))); if (/year|שנה/.test(key)) v = String(Math.min(hi, Math.max(lo, 2001 + round))); }
    else if (el.type === 'date') v = day(2 + round);
    else if (el.type === 'time') v = (10 + round) + ':00';
    else if (el.type === 'datetime-local') v = day(2 + round) + 'T1' + round + ':00';
    else if (el.type === 'email' || /mail/.test(key)) v = 'user' + round + '@example.com';
    else if (el.type === 'tel' || /phone|tel|טלפון|נייד/.test(key)) v = '05012345' + (10 + round);
    else if (el.type === 'url') v = 'https://example.com/' + round;
    else if (el.type === 'color') v = '#336699';
    else if (el.type === 'password') v = 'Passw0rd-' + round;
    else v = 'בדיקה ' + (round + 1);
    if (v !== null) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); filled++; }
  } return filled; }"""
# --- Customer view (gate VIEW, CALIBRATING): what a visitor sees and can do, on a desktop and on a phone. -------------------
# Console errors, failed or error-status requests of the product itself, images that did not load or never show, a page that
# did not load or is blank, internal links and anchors that lead nowhere, buttons that do nothing or cannot be pressed.
# Everything here is generic (it never knows the product) and bounded (VIEW_BUDGET_S, caps per kind); a part that could not
# run is NAMED in out["view"]["not_run"], never counted as a pass. Same-origin only: the sandbox has no network, so an
# external address always fails there and says nothing about the product.
VIEW_BUDGET_S = 40
VIEW_PORTS = (("desktop", 1280, 900, False), ("mobile", 390, 844, True))
VIEW_PAGE = """() => { const vis = (el) => { const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && parseFloat(s.opacity || '1') > 0.05 && r.width > 0 && r.height > 0; };
  const text = (document.body.innerText || '').replace(/\\s+/g, ' ').trim();
  const shown = [...document.querySelectorAll('img, canvas, video, svg, input, button, select, textarea, a[href]')].filter(vis).length;
  const imgs = [...document.images].map((im, i) => ({i, src: (im.currentSrc || im.getAttribute('src') || '').slice(0, 90),
    complete: im.complete, w: im.naturalWidth, h: im.naturalHeight, shown: vis(im),
    svg: /\\.svg(\\?|#|$)|^data:image\\/svg/i.test(im.currentSrc || im.getAttribute('src') || ''),
    skip: !!im.closest('[hidden], [aria-hidden=true], dialog, [role=dialog], [role=tabpanel], details, template, noscript, [class*=modal], [class*=slide], [class*=carousel], [class*=swiper], [class*=tab], [class*=drawer], [class*=menu], [class*=lightbox]')}));
  const big = [...document.querySelectorAll('canvas')].some(c => { const r = c.getBoundingClientRect(); return r.width * r.height > 0.5 * innerWidth * innerHeight; });
  return {text: text.length, shown, imgs, canvas: big, height: document.documentElement.scrollHeight}; }"""
VIEW_LINKS = """() => { const hrefs = [], anchors = [];
  for (const a of document.querySelectorAll('a[href]')) { const raw = (a.getAttribute('href') || '').trim();
    if (!raw || /^(tel|mailto|sms|javascript|data|blob):/i.test(raw)) continue;
    const label = ((a.innerText || a.getAttribute('aria-label') || raw).trim()).slice(0, 40);
    if (raw[0] === '#') { const id = decodeURIComponent(raw.slice(1));
      if (id && id !== 'top' && !document.getElementById(id) && !document.getElementsByName(id).length) anchors.push([raw, label]); continue; }
    let u; try { u = new URL(raw, location.href); } catch (e) { continue; }
    if (u.origin !== location.origin) continue;
    if (!hrefs.some(h => h[0] === u.pathname + u.search)) hrefs.push([u.pathname + u.search, label]); }
  return {hrefs, anchors}; }"""
VIEW_BUTTONS = """() => { let n = 0; const out = [];
  for (const el of document.querySelectorAll('button, [role=button], input[type=button]')) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || r.width === 0 || r.height === 0 || el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
    if (el.matches('[type=submit], [type=reset]') || (el.tagName === 'BUTTON' && !el.getAttribute('type') && el.closest('form'))) continue;
    el.setAttribute('data-omni-btn', String(n++)); out.push(((el.innerText || el.value || el.getAttribute('aria-label') || '').trim() || el.tagName.toLowerCase()).slice(0, 40)); }
  return out; }"""
VIEW_STATE = """() => { const h = document.documentElement.outerHTML; let x = 0;
  for (let i = 0; i < h.length; i++) x = (x * 31 + h.charCodeAt(i)) | 0;
  return [location.href, h.length, x, Math.round(scrollY), document.querySelectorAll('*').length].join('|'); }"""

def view_audit(b):
    """One pass per viewport on "/" (a fresh context: no state from the forms' clicks in the page). Fills out["view"] and findings."""
    t0 = time.time()
    v = {"status": "OK", "viewports": [], "images": {"total": 0, "broken": 0}, "links": {"checked": 0, "broken": 0},
         "buttons": {"checked": 0, "dead": 0}, "console": 0, "failed_requests": 0, "not_run": [], "limits_hit": []}
    out["view"] = v
    hidden_by_port = {}
    def add(kind, vp, message):
        if sum(1 for f in out["findings"] if f.get("kind") == kind) < 5:
            out["findings"].append({"kind": kind, "viewport": vp, "message": ("[%s] " % vp) + message[:380]})
    for vp, w, h, mobile in VIEW_PORTS:
        if time.time() - t0 > VIEW_BUDGET_S:
            v["not_run"].append("%s: time budget %s s" % (vp, VIEW_BUDGET_S)); v["limits_hit"].append("time"); continue
        con, bad, failed, popups, reqs_all = [], [], [], [], []
        try:
            ctx = b.new_context(viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile, locale="he-IL")
            pg = ctx.new_page()
            def on_console(m):
                if m.type == "error" and not m.text.startswith("Failed to load resource"):
                    con.append(m.text[:200])
            pg.on("console", on_console)
            pg.on("pageerror", lambda e: con.append("uncaught: " + str(e)[:200]))
            def on_resp(r):
                if r.url.startswith(base) and r.status >= 400 and not r.url.endswith("/favicon.ico"):
                    bad.append("%s %s -> %s" % (r.request.method, r.url[len(base):][:80], r.status))
            def on_fail(r):
                if r.url.startswith(base) and "ERR_ABORTED" not in str(r.failure):
                    failed.append("%s %s (%s)" % (r.method, r.url[len(base):][:80], str(r.failure)[:60]))
            pg.on("response", on_resp)
            pg.on("requestfailed", on_fail)
            pg.on("request", lambda r: reqs_all.append(r.url) if r.url.startswith(base) else None)
            pg.on("dialog", lambda d: (popups.append("dialog"), d.accept()))
            ctx.on("page", lambda p2: popups.append("page") if p2 is not pg else None)
            resp = pg.goto(base + "/", wait_until="load", timeout=15000)
            if resp is None or resp.status >= 400:
                add("page_not_loaded", vp, 'the home page answered %s instead of a page' % (resp.status if resp else "nothing"))
                continue
            pg.wait_for_timeout(800)
            for _ in range(40):                                    # scroll through the page so lazy images and sections load
                if not pg.evaluate("() => { const y = scrollY; scrollBy(0, innerHeight * 0.9); return scrollY > y; }"):
                    break
                pg.wait_for_timeout(120)
            pg.wait_for_timeout(700)
            pg.evaluate("() => scrollTo(0, 0)")
            page = pg.evaluate(VIEW_PAGE)
            if page["text"] < 15 and page["shown"] < 2:
                add("blank_page", vp, "the home page is blank: %s characters of text and %s visible elements" % (page["text"], page["shown"]))
            broken = [i for i in page["imgs"] if i["src"] and i["complete"] and i["w"] == 0 and not i["svg"]]
            v["images"]["total"] += len(page["imgs"]); v["images"]["broken"] += len(broken)
            for i in broken[:3]:
                add("broken_image", vp, "an image did not load: %s" % i["src"])
            for i in page["imgs"]:
                if i["w"] >= 120 and i["h"] >= 80 and not i["skip"]:
                    hidden_by_port.setdefault((i["i"], i["src"]), {})[vp] = i["shown"]
            for e in con[:3]:
                add("console_error", vp, "console error on load: " + e)
            v["console"] += len(con)
            for e in (bad + failed)[:3]:
                add("request_failed", vp, "the product's own request failed: " + e)
            v["failed_requests"] += len(bad) + len(failed)
            if vp == "desktop":
                lk = pg.evaluate(VIEW_LINKS)
                for raw, label in lk["anchors"][:3]:
                    add("broken_link", vp, 'the link "%s" points to %s but nothing on the page has that id' % (label, raw))
                v["links"]["broken"] += len(lk["anchors"])
                for path, label in lk["hrefs"][:25]:
                    if time.time() - t0 > VIEW_BUDGET_S:
                        v["limits_hit"].append("links"); break
                    v["links"]["checked"] += 1
                    try:
                        st = pg.request.get(base + path, timeout=5000, max_redirects=5).status
                    except Exception as exc:
                        st = "no answer (%s)" % str(exc)[:50]
                    if not isinstance(st, int) or st >= 400:
                        v["links"]["broken"] += 1
                        add("broken_link", vp, 'the link "%s" -> %s answers %s' % (label, path[:80], st))
            names = pg.evaluate(VIEW_BUTTONS)
            if page["canvas"]:
                v["not_run"].append("%s: buttons (a canvas fills the screen: a game, judged by its own probe)" % vp)
                names = []
            for n, name in enumerate(names[:12]):
                if time.time() - t0 > VIEW_BUDGET_S:
                    v["limits_hit"].append("buttons"); break
                v["buttons"]["checked"] += 1
                sel = '[data-omni-btn="%d"]' % n
                try:
                    before = pg.evaluate(VIEW_STATE); mark = len(reqs_all); npop = len(popups)
                    pg.locator(sel).first.click(timeout=2500)
                    pg.wait_for_timeout(600)
                    after = pg.evaluate(VIEW_STATE)
                    if before == after and len(reqs_all) == mark and len(popups) == npop:
                        v["buttons"]["dead"] += 1
                        add("dead_button", vp, 'the button "%s" did nothing when pressed: no request, no change on the page' % name)
                except Exception as exc:
                    reason = str(exc).split("\n")[0][:90]
                    v["buttons"]["dead"] += 1
                    add("button_blocked", vp, 'the button "%s" could not be pressed: %s' % (name, reason))
                finally:
                    try:
                        if pg.url.rstrip("/") != base:
                            pg.goto(base + "/", wait_until="load", timeout=10000); pg.evaluate(VIEW_BUTTONS)
                    except Exception:
                        pass
            ctx.close()
        except Exception as exc:
            v["status"] = "PARTIAL"; v["not_run"].append("%s: %s: %s" % (vp, type(exc).__name__, str(exc)[:120]))
    for (idx, src), seen in hidden_by_port.items():
        if len(seen) == len(VIEW_PORTS) and not any(seen.values()):
            add("asset_not_visible", "all", "an image loaded but is never visible on a desktop or a phone screen: %s" % src)
    if v["not_run"] and v["status"] == "OK":
        v["status"] = "PARTIAL"
try:
  phase = "launch"
  with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                          args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    page = b.new_page(viewport={"width": 1280, "height": 900}, locale="he-IL")
    page.on("pageerror", lambda e: out["page_errors"].append(str(e)[:300]))
    reqs = []
    def on_resp(r):
        if r.url.startswith(base):
            reqs.append((r.request.method, r.url[len(base):], r.status))
            if r.status >= 500:
                out["server_errors"].append("%s %s -> %s" % (r.request.method, r.url[len(base):], r.status))
    page.on("response", on_resp)
    phase = "load"
    page.goto(base + "/", wait_until="load", timeout=15000)
    page.wait_for_timeout(1500)
    phase = "forms"
    nforms = min(page.evaluate("() => document.forms.length"), 5)
    for i in range(nforms):
        rounds = []
        for rnd in range(2):
            page.evaluate(VISIBLE)
            hidden = page.evaluate(HIDDEN)
            shown = page.evaluate(SNAP)
            text_before = page.evaluate("() => document.body.innerText")
            page.evaluate(FILL, [i, rnd])
            mark = len(reqs)
            submitted = page.evaluate("""(i) => { const f = document.forms[i]; if (!f) return false;
              const btn = f.querySelector('[type=submit], button:not([type])');
              if (btn) { btn.click(); return true; }
              if (f.requestSubmit) { f.requestSubmit(); return true; } return false; }""", i)
            page.wait_for_timeout(1500)
            new = reqs[mark:]
            writes = [r for r in new if r[0] != "GET"]
            ok_write = any(200 <= r[2] < 300 for r in writes)
            changed = page.evaluate("() => document.body.innerText") != text_before
            revealed = page.evaluate(REVEALED, hidden)
            updated = page.evaluate(UPDATED, shown)
            rounds.append({"submitted": submitted, "requests": ["%s %s %s" % r for r in new][:6],
                           "ok_write": ok_write, "text_changed": changed, "revealed": revealed[:3],
                           "updated": updated[:3]})
            if rnd == 0:
                page.wait_for_timeout(6000)  # let transient messages time out, like a person reading
        fid = page.evaluate("(i) => { const f = document.forms[i]; return f ? (f.id || f.getAttribute('name') || ('form ' + (i + 1))) : ''; }", i)
        out["forms"].append({"form": fid, "rounds": rounds})
        first, second = rounds[0], rounds[1]
        if first["submitted"] and not first["requests"] and not first["text_changed"]:
            finding("dead_form", "form %r: submitting it sent no request and changed nothing on the page" % fid)
        elif feedback_missing(first, second):
            finding("feedback_disappears", "form %r: the first submit showed %r, the second successful submit showed no message at all "
                    "(an element hidden after the first message is never shown again)" % (fid, first["revealed"][0]))
    phase = "view"
    try:
        view_audit(b)
    except Exception as exc:                  # the customer-view pass never takes the form check down with it, and never reads as a pass
        out["view"] = {"status": "NOT_RUN", "not_run": ["%s: %s" % (type(exc).__name__, str(exc)[:200])]}
    b.close()
except BaseException as exc:
  import traceback
  traceback.print_exc()                      # the full traceback first, the one-line summary LAST: the caller keeps the tail
  crash(exc)
  srv.terminate()
  sys.exit(1)
srv.terminate()
for e in out["page_errors"][:3]:
    finding("page_error", "uncaught JavaScript error: " + e)
for e in out["server_errors"][:3]:
    finding("server_error", "server error during the browser flow: " + e)
print("OMNI_BROWSER_PROBE " + json.dumps(out, ensure_ascii=False))
'''

import inspect as _inspect  # noqa: E402
PROBE = PROBE.replace('#FEEDBACK_MISSING#', _inspect.getsource(feedback_missing))   # one rule, run in both places

BLOCKING = ('page_error', 'dead_form', 'feedback_disappears', 'server_error')

# Gate VIEW (skill_units.gate.CALIBRATING): what a visitor sees and can do, on a desktop and on a phone. It warns by default
# (the owner's rule of 2026-11-16: a new gate warns on three builds before it blocks): the findings are in last_probe['view'],
# in the build log and in the evidence of every build. OMNI_GATE_VIEW = block | warn | off. In block mode a finding fails the
# build as a BROWSER failure with the repair text below, so the repair loop gets the exact element and the exact fix.
VIEW_GATE = 'VIEW'
VIEW_FIX = {
    'console_error': 'Open the page, read the console error named here and remove its cause (a wrong selector, a missing '
                     'element, a failed call). The page must load with an empty console.',
    'request_failed': 'The product asked its own server for something that is missing or failed. Fix the path in the page, or '
                      'add the route or file it asks for; a page must not request an address nobody serves.',
    'broken_image': 'The image address does not load. Point it at a file that exists and is served (or an inline data URI), '
                    'keep the alt text, and never leave an <img> with an empty or wrong src.',
    'broken_link': 'The link leads nowhere. Add the page or section it names (an anchor needs an element with that id), or '
                   'point the link at a page that exists. Do not leave "#" placeholders or dead routes.',
    'dead_button': 'The button gives the visitor no sign that anything happened. Attach its handler, or make it do what its '
                   'label says (open, close, save, filter, navigate) with a visible change; remove a button that has no job.',
    'button_blocked': 'Something covers the button or it is outside the screen, so a visitor cannot press it. Fix the layout '
                      '(z-index, position, overflow, an invisible layer on top) so a normal click or tap reaches it.',
    'blank_page': 'The home page shows (almost) nothing. Make the server answer with the real page, with its content visible '
                  'on load, and not an empty shell that depends on a script that failed.',
    'page_not_loaded': 'The home page did not load as a page. "/" must answer 200 with the product page.',
    'asset_not_visible': 'An image that loads is hidden on every screen size (display:none, zero size, or covered). Show it '
                         'where the design places it, or remove it: the customer paid for it and must see it.',
}
VIEW_KINDS = tuple(VIEW_FIX)


def view_mode() -> str:
    """block | warn | off (OMNI_GATE_VIEW; any other value raises, no silent default)."""
    from .skill_units import gate as G
    return G.mode(VIEW_GATE)


def view_repair_text(findings) -> str:
    """The correction text of a VIEW failure: each finding with its viewport and element, then the fix for each kind once."""
    lines = [f"- {f.get('message', '')}" for f in findings[:12]]
    kinds = []
    for f in findings:
        if f.get('kind') in VIEW_FIX and f['kind'] not in kinds:
            kinds.append(f['kind'])
    fixes = [f"- {k}: {VIEW_FIX[k]}" for k in kinds]
    return ('A headless browser loaded "/" on a desktop (1280x900) and on a phone (390x844), scrolled the whole page, '
            'followed its own links and pressed its buttons. What it found:\n' + '\n'.join(lines)
            + '\nHow to fix:\n' + '\n'.join(fixes))

# A probe that dies before it prints its result (Chromium failed to launch, the page load timed out on a slow runner, the
# process was killed) is run again, at most this many times in all. A probe that DID report (findings, forms) is never run
# again: a real product failure is a result, and it fails on the first run. After the last attempt the check is UNVERIFIED
# as before: a retry can only turn "no result" into a result, never a failure into a pass.
PROBE_ATTEMPTS = 3
RETRY_PAUSE_SECONDS = 1.0          # attempt n waits n * this before attempt n + 1


def describe_exit(returncode) -> str:
    """How a probe process ended, in words: 'exit 1', 'killed by SIGKILL', 'exit 137 (SIGKILL, 128+9)', 'timed out'."""
    import signal
    try:
        rc = int(returncode)
    except (TypeError, ValueError):
        return f'exit {returncode!r}'
    if rc < 0:
        try:
            return f'killed by {signal.Signals(-rc).name}'
        except ValueError:
            return f'killed by signal {-rc}'
    if rc == 124:
        return 'exit 124 (timed out)'
    if 128 < rc < 160:
        try:
            return f'exit {rc} ({signal.Signals(rc - 128).name}, 128+{rc - 128})'
        except ValueError:
            pass
    return f'exit {rc}'


def probe_tail(result, limit: int = 1500) -> str:
    """The end of what the probe printed: stderr first (the traceback, OMNI_PROBE_CRASH), then stdout."""
    stderr = str(result.get('stderr', '') or '').strip()
    stdout = str(result.get('stdout', '') or '').strip()
    return ('stderr: ' + stderr[-limit:] if stderr else 'stderr: (empty)') + \
           ('\nstdout: ' + stdout[-400:] if stdout else '\nstdout: (empty)')


def parse_probe_output(stdout: str) -> dict | None:
    for line in reversed((stdout or '').splitlines()):
        if line.startswith('OMNI_BROWSER_PROBE '):
            try:
                return json.loads(line[len('OMNI_BROWSER_PROBE '):])
            except ValueError:
                return None
    return None


class BrowserFlowExecutor:
    """After the checks, tests, preview smoke and quality gate pass, click
    through the product in a real browser. Blocking findings become a
    repairable BROWSER failure with the exact observation. If the browser
    sandbox is not available the build is not failed for that reason: the
    report records `browser_check: unavailable` so nobody reads it as passed."""

    def __init__(self, inner, *, enabled: bool = True, sleep=None):
        self._inner = inner
        self._enabled = enabled
        self._sleep = sleep
        self.last_probe: dict | None = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        return self.check(repository=repository, spec=spec, report=report)

    def check(self, *, repository, spec, report):
        """This stage's own check on a report in which everything before it passed (VerificationGroup runs it
        directly; execute() keeps the standalone short-circuit)."""
        if not self._enabled:
            return report
        from .verification_verdict import no_checks, reraise_control, unverified
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            self.last_probe = {'status': 'unavailable', 'reason': 'no sandbox runner'}
            return unverified(BROWSER_FAILURE_ID, 'no sandbox runner', report.build_log)       # T4: never a pass
        notes: list[str] = []                  # one line per attempt that produced no result: goes to the build log
        result: dict = {}
        probe = None
        tail = ''
        try:
            staged, argv = staged_script(repository, 'browser_probe', PROBE)
            for attempt in range(1, PROBE_ATTEMPTS + 1):
                result = run(staged, argv, 'browser-probe', profile=BROWSER_PROFILE)
                stdout = str(result.get('stdout', ''))
                probe = parse_probe_output(stdout)
                tail = probe_tail(result)
                if probe is not None:
                    break
                notes.append(f'browser probe attempt {attempt}/{PROBE_ATTEMPTS} produced no result '
                             f"({describe_exit(result.get('returncode'))}); {probe_tail(result, 600)}")
                if attempt < PROBE_ATTEMPTS:
                    notes[-1] += f'; retrying in {attempt * RETRY_PAUSE_SECONDS:g}s'
                    (self._sleep or time.sleep)(attempt * RETRY_PAUSE_SECONDS)
        except TypeError:
            self.last_probe = {'status': 'unavailable', 'reason': 'sandbox runner has no browser profile'}
            return unverified(BROWSER_FAILURE_ID, 'sandbox runner has no browser profile', report.build_log)
        except Exception as exc:
            reraise_control(exc)                       # T4: cancel / ledger / budget stop the build
            self.last_probe = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
            return unverified(BROWSER_FAILURE_ID, f'{type(exc).__name__}: {exc}', report.build_log)
        log = report.build_log + ''.join('\n' + n for n in notes)
        if probe is None:
            how = describe_exit(result.get('returncode'))
            self.last_probe = {'status': 'unavailable', 'reason': 'probe produced no result', 'exit': how,
                               'attempts': PROBE_ATTEMPTS, 'tail': tail}
            # the message is part of the failure signature (autonomous_core.failure_signature), so it carries the stable
            # part (the way the process ended); the volatile tail is in the build log and in last_probe
            return unverified(BROWSER_FAILURE_ID, f'the probe produced no result ({how}, {PROBE_ATTEMPTS} attempts)', log)
        if (not isinstance(probe, dict) or not isinstance(probe.get('forms'), list)
                or not isinstance(probe.get('findings'), list)):
            self.last_probe = {'status': 'unavailable', 'reason': 'malformed probe result', 'tail': tail}
            return unverified(BROWSER_FAILURE_ID, 'malformed probe result (expected an object with forms and '
                              'findings lists)', log)
        if int(result.get('returncode', 0) or 0) != 0:
            self.last_probe = {'status': 'unavailable', 'reason': f"probe exited {result.get('returncode')}", 'tail': tail}
            return unverified(BROWSER_FAILURE_ID, f"the probe exited {result.get('returncode')} (a PASS payload "
                              'does not override a failed process)', log)
        # T4 + Matt 2026-10-21: the page itself is a real check. The probe prints only after "/" loaded and was observed
        # for JavaScript and server errors (page_errors / server_errors), so a product without forms (a content site)
        # is judged on that, not refused. NO_CHECKS only when the evidence shows neither a page observation nor a form.
        page_observed = isinstance(probe.get('page_errors'), list) and isinstance(probe.get('server_errors'), list)
        if not probe['forms'] and not probe['findings'] and not page_observed:
            self.last_probe = {'status': 'no_checks', 'forms': 0, 'findings': []}
            return no_checks(BROWSER_FAILURE_ID, 'neither the page nor any form was observed on "/"', log)
        blocking = [f for f in probe.get('findings', []) if f.get('kind') in BLOCKING]
        self.last_probe = {'status': 'failed' if blocking else 'passed', 'forms': len(probe.get('forms', [])),
                           'findings': probe.get('findings', [])}
        if notes:
            self.last_probe['retried'] = len(notes)          # the probe reported only after this many attempts that did not
        view_blocking, log = self._judge_view(probe, log)
        if view_blocking is not None and not blocking and view_blocking == 'unverified':
            return unverified(BROWSER_FAILURE_ID, 'the customer-view pass did not run: ' + '; '.join(
                (probe.get('view') or {}).get('not_run') or ['no result']), log)
        view_failed = [f for f in probe.get('findings', []) if f.get('kind') in VIEW_KINDS] if view_blocking == 'block' else []
        if not blocking and not view_failed:
            return ExecutionReport(report.passed, report.failures, log) if (notes or self.last_probe.get('view')) else report
        failed = blocking + view_failed
        if view_failed:
            self.last_probe['status'] = 'failed'
        message = 'the product misbehaves in a real browser: ' + '; '.join(f['message'] for f in failed[:4])
        detail = ''
        if blocking:
            detail = ('A headless browser opened "/", filled every form with plausible values and submitted it twice. '
                      'Fix the page so every action gives visible feedback every time (do not leave a message element '
                      'permanently hidden after its first use), and so no JavaScript error is thrown.\n'
                      + json.dumps(probe.get('forms', [])[:4], ensure_ascii=False)[:1500])
        if view_failed:
            detail = (detail + '\n' if detail else '') + view_repair_text(view_failed)
        return ExecutionReport(False, (AcceptanceFailure(BROWSER_FAILURE_ID, message, detail),),
                               log + '\n' + message)

    def _judge_view(self, probe, log):
        """The VIEW gate on a probe that reported. Returns (mode or 'unverified' or None, log). None: the probe has no view
        pass (an older probe result) or the gate is off. warn: recorded in last_probe['view'] and the log, nothing fails.
        A view pass that did not run is never a pass: warn names it, block returns 'unverified'."""
        mode = view_mode()                      # a bad OMNI_GATE_VIEW raises here, on every probe, never in silence
        view = probe.get('view')
        if mode == 'off' or view is None:       # PROBE always writes out["view"] (NOT_RUN when the pass crashed): None = a result from before the gate
            return None, log
        if not isinstance(view, dict):
            view = {'status': 'NOT_RUN', 'not_run': ['the view pass returned %s, not an object' % type(view).__name__]}
        found = [f for f in probe.get('findings', []) if f.get('kind') in VIEW_KINDS]
        status = view.get('status') if view.get('status') in ('OK', 'PARTIAL', 'NOT_RUN') else 'NOT_RUN'
        self.last_probe['view'] = {'mode': mode, 'status': status, 'images': view.get('images'), 'links': view.get('links'),
                                   'buttons': view.get('buttons'), 'console': view.get('console'),
                                   'failed_requests': view.get('failed_requests'), 'not_run': list(view.get('not_run') or [])[:6],
                                   'limits_hit': list(view.get('limits_hit') or [])[:6], 'findings': found[:20]}
        for f in found[:8]:
            log += '\nGATE_WARN gate=VIEW mode=%s %s: %s' % (mode, f.get('kind'), f.get('message', ''))
        if status == 'NOT_RUN' or (status == 'PARTIAL' and not found and mode == 'block' and not view.get('images')):
            log += '\nGATE_NOT_RUN gate=VIEW mode=%s %s' % (mode, '; '.join(self.last_probe['view']['not_run']))
            return ('unverified' if mode == 'block' else mode), log
        return mode, log
