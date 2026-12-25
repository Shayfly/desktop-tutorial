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
import logging
import time

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .sandbox_script import staged_script

def feedback_missing(first, second):
    """The second of two successful saves told the user nothing: the first revealed a message, the second neither
    revealed one nor changed the words of a visible one (production 2026-11-17, bld_d36b3b4e: a lead form that kept
    its success line and rewrote it per save was failed by the old rule, which only counted a revealed element).
    Pure and browser-free: PROBE runs this same source in the sandbox, and the unit tests run it here."""
    return bool(first["revealed"]) and bool(second["ok_write"]) and not second["revealed"] and not second.get("updated")


_LOG = logging.getLogger(__name__)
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
import threading
DONE = []
def finish():
    """Print the result once: the normal end, or the watchdog's."""
    if DONE:
        return
    DONE.append(1)
    srv.terminate()
    for e in out["page_errors"][:3]:
        finding("page_error", "uncaught JavaScript error: " + e)
    for e in out["server_errors"][:3]:
        finding("server_error", "server error during the browser flow: " + e)
    print("OMNI_BROWSER_PROBE " + json.dumps(out, ensure_ascii=False), flush=True)

def view_watchdog():
    if DONE:
        return
    v = out.setdefault("view", {"status": "NOT_RUN", "not_run": [], "limits_hit": []})
    v["status"] = "PARTIAL" if v.get("viewports") else "NOT_RUN"
    v.setdefault("not_run", []).append("hard wall clock of %s s: a page did not answer the customer-view pass" % VIEW_HARD_S)
    v.setdefault("limits_hit", []).append("hard_wall")
    finish()
    os._exit(0)

# --- Customer view (gate VIEW, CALIBRATING): what a visitor sees, on a desktop and on a phone. ---------------------------------
# Only what no other gate measures (AGENTS.md law 9: click_flow's FLOW already clicks every promised action and reads its links
# and anchors; visual_qa already blocks a visible broken image and sideways overflow): an image that did not load (also one far
# below the fold, and one only a phone loads), the hero image that loads and is never shown, a home page that stays blank, a
# file the product itself asks for and does not have, and a console error on the phone. Each rule is narrowed so that a working
# site gives no finding (tests/test_customer_view_probe_real.py: 16 working sites, 0 findings): a request that is an API call
# (fetch / XHR) is never judged, an image from another origin never is (the sandbox has no network), a canvas or a video is
# content, a section hidden until the visitor acts is not an asset that fails to appear. Same origin only. Bounded twice: a budget
# between steps (VIEW_BUDGET_S) and a hard wall clock (VIEW_HARD_S) that reports what was measured and ends the run, so a page that
# locks its main thread can never take the sandbox's 150 s with it. A part that did not run is NAMED in out["view"]["not_run"].
VIEW_BUDGET_S = 12
VIEW_HARD_S = 25
VIEW_PORTS = (("desktop", 1280, 900, False), ("mobile", 390, 844, True))
VIEW_PAGE = """() => { const vis = (el) => { const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const text = (document.body.innerText || '').replace(/\\s+/g, ' ').trim();
  const media = [...document.querySelectorAll('canvas, video, svg, iframe, input, button, select, textarea')].filter(vis).length;
  const own = (u) => { if (!u) return false; if (/^data:/i.test(u)) return true; try { return new URL(u, location.href).origin === location.origin; } catch (e) { return false; } };
  const hidden = '[hidden], [aria-hidden=true], dialog, [role=dialog], [role=tabpanel], details, template, noscript, [class*=modal], [class*=slide], [class*=carousel], [class*=swiper], [class*=tab], [class*=drawer], [class*=menu], [class*=lightbox], [class*=accordion], [class*=collapse], [class*=popup], [class*=hover]';
  const imgs = [...document.images].map((im, i) => { const u = im.currentSrc || im.getAttribute('src') || '';
    return {i, src: u.slice(0, 90), own: own(u), complete: im.complete, w: im.naturalWidth, h: im.naturalHeight, shown: vis(im),
    svg: /\\.svg(\\?|#|$)|^data:image\\/svg/i.test(u), skip: !!im.closest(hidden), chrome: !!im.closest('nav, header, footer, aside')}; });
  const canvas = [...document.querySelectorAll('canvas')].some(vis);
  return {text: text.length, media, imgs, canvas}; }"""

def view_audit(b, done):
    """One pass per viewport on "/", in a fresh context (no state from the forms). Fills out["view"] and findings."""
    t0 = time.time()
    v = {"status": "OK", "viewports": [], "images": {"total": 0, "broken": 0}, "console": 0, "failed_requests": 0,
         "not_run": [], "limits_hit": []}
    out["view"] = v
    hero_seen = {}
    def add(kind, vp, message):
        if sum(1 for f in out["findings"] if f.get("kind") == kind) < 5:
            out["findings"].append({"kind": kind, "viewport": vp, "message": ("[%s] " % vp) + message[:380]})
    for vp, w, h, mobile in VIEW_PORTS:
        if time.time() - t0 > VIEW_BUDGET_S:
            v["not_run"].append("%s: time budget %s s" % (vp, VIEW_BUDGET_S)); v["limits_hit"].append("time"); continue
        con, bad = [], []
        try:
            ctx = b.new_context(viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile, locale="he-IL")
            pg = ctx.new_page()
            pg.set_default_timeout(4000)
            pg.set_default_navigation_timeout(8000)
            def on_console(m):
                if m.type == "error" and not m.text.startswith("Failed to load resource"):
                    con.append(m.text[:200])
            if mobile:                                   # the desktop's own console errors are page_error (blocking) and visual_qa's
                pg.on("console", on_console)
                pg.on("pageerror", lambda e: con.append("uncaught: " + str(e)[:200]))
            def on_resp(r):
                # a file the page needs and the product does not serve; an API call (fetch / XHR) may answer 401, 404, 409 on purpose
                if (r.url.startswith(base) and r.status >= 400 and not r.url.endswith("/favicon.ico")
                        and r.request.resource_type in ("image", "stylesheet", "script", "font", "media")):
                    bad.append("%s -> %s" % (r.url[len(base):][:80], r.status))
            pg.on("response", on_resp)
            resp = pg.goto(base + "/", wait_until="load", timeout=8000)
            if resp is None or resp.status >= 400:
                add("page_not_loaded", vp, 'the home page answered %s instead of a page' % (resp.status if resp else "nothing"))
                ctx.close(); continue
            pg.wait_for_timeout(300)
            for _ in range(25):                          # scroll through the page so lazy images and sections load
                if not pg.evaluate("() => { const y = scrollY; scrollBy(0, innerHeight * 0.9); return scrollY > y; }"):
                    break
                pg.wait_for_timeout(60)
            pg.wait_for_timeout(400)
            pg.evaluate("() => scrollTo(0, 0)")
            page = pg.evaluate(VIEW_PAGE)
            for _ in range(8):                           # content that arrives after a short delay (a script, a timer) is not blank
                if page["text"] >= 15 or page["media"] >= 1 or page["imgs"]:
                    break
                pg.wait_for_timeout(300)
                page = pg.evaluate(VIEW_PAGE)
            if page["text"] < 15 and page["media"] < 1 and not any(i["shown"] for i in page["imgs"]):
                add("blank_page", vp, "the home page stays blank: %s characters of text and nothing else visible after 3 seconds" % page["text"])
            own_imgs = [i for i in page["imgs"] if i["own"]]
            broken = [i for i in own_imgs if i["src"] and i["complete"] and i["w"] == 0 and not i["svg"]]
            v["images"]["total"] += len(own_imgs); v["images"]["broken"] += len(broken)
            for i in broken[:3]:
                add("broken_image", vp, "an image did not load: %s" % i["src"])
            hero = None if page["canvas"] else next((i for i in page["imgs"] if i["own"] and i["w"] >= 300 and i["h"] >= 200 and not i["skip"] and not i["chrome"]), None)   # a game keeps its sprites off screen
            if hero:
                hero_seen[vp] = (hero["i"], hero["src"], hero["shown"])
            for e in con[:3]:
                add("console_error", vp, "console error on the phone: " + e)
            v["console"] += len(con)
            for e in bad[:3]:
                add("request_failed", vp, "the product does not serve a file its own page asks for: " + e)
            v["failed_requests"] += len(bad)
            v["viewports"].append(vp)
            ctx.close()
        except Exception as exc:
            v["status"] = "PARTIAL"; v["not_run"].append("%s: %s: %s" % (vp, type(exc).__name__, str(exc)[:120]))
    if len(hero_seen) == len(VIEW_PORTS) and len({x[:2] for x in hero_seen.values()}) == 1 and not any(x[2] for x in hero_seen.values()):
        add("asset_not_visible", "all", "the main image loads and is never visible on a desktop or a phone screen: %s" % next(iter(hero_seen.values()))[1])
    if v["not_run"] and v["status"] == "OK":
        v["status"] = "PARTIAL"
    done()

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
    wall = threading.Timer(VIEW_HARD_S, view_watchdog)    # a page that locks its main thread: report what was measured, end the run
    wall.daemon = True
    wall.start()
    try:
        view_audit(b, wall.cancel)
    except Exception as exc:                  # the customer-view pass never takes the form check down with it, and never reads as a pass
        wall.cancel()
        out["view"] = {"status": "NOT_RUN", "not_run": ["%s: %s" % (type(exc).__name__, str(exc)[:200])]}
    b.close()
except BaseException as exc:
  import traceback
  traceback.print_exc()                      # the full traceback first, the one-line summary LAST: the caller keeps the tail
  crash(exc)
  srv.terminate()
  sys.exit(1)
finish()
'''

import inspect as _inspect  # noqa: E402
PROBE = PROBE.replace('#FEEDBACK_MISSING#', _inspect.getsource(feedback_missing))   # one rule, run in both places

BLOCKING = ('page_error', 'dead_form', 'feedback_disappears', 'server_error')

# Gate VIEW (skill_units.gate.CALIBRATING): what a visitor sees and can do, on a desktop and on a phone. It warns by default
# (the owner's rule of 2026-11-16: a new gate warns on three builds before it blocks): the findings are in last_probe['view'],
# in the build log and in the evidence of every build. OMNI_GATE_VIEW = block | warn | off. In block mode a finding fails the
# build as a BROWSER failure with the repair text below, so the repair loop gets the exact element and the exact fix.
VIEW_GATE = 'VIEW'
# What VIEW does NOT judge, on purpose (AGENTS.md law 9): a button that does nothing, a link or an anchor that leads nowhere
# (click_flow, gate FLOW: FLOW_DEAD_BUTTON, FLOW_LINK_BROKEN, FLOW_ANCHOR_MISSING), a visible image that failed (visual_qa
# broken_image, blocking), an uncaught error on the desktop (page_error, blocking).
VIEW_FIX = {
    'console_error': 'Open the page at a phone width (390 px), read the console error named here and remove its cause (a wrong '
                     'selector, a missing element, a failed call). The page must load with an empty console on a phone.',
    'request_failed': 'The page asks for a file (image, stylesheet, script, font) that the product does not serve. Fix the path in '
                      'the page, or add the file; a page must not request an address nobody serves.',
    'broken_image': 'The image address does not load. Point it at a file that exists and is served (or an inline data URI), '
                    'keep the alt text, and never leave an <img> with an empty or wrong src. Check the images below the first '
                    'screen and the ones a phone loads (<picture>, srcset) too.',
    'blank_page': 'The home page shows (almost) nothing. Make the server answer with the real page, with its content visible '
                  'on load, and not an empty shell that depends on a script that failed.',
    'page_not_loaded': 'The home page did not load as a page. "/" must answer 200 with the product page.',
    'asset_not_visible': 'The main image loads but is hidden on every screen size (display:none, zero size). Show it where the '
                         'design places it, or remove it: the customer paid for it and must see it.',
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
            'looked at its images and its console. What it found:\n' + '\n'.join(lines)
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
            # the evidence row (release_policy browser_flow reads last_probe['status']) must not say passed for a pass that did not run
            self.last_probe['status'] = 'unavailable'
            self.last_probe['reason'] = 'the customer-view pass did not run: ' + '; '.join(
                (probe.get('view') or {}).get('not_run') or ['no result'])[:260]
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
        not_run = [str(x)[:200] for x in (view.get('not_run') or [])][:6]
        self.last_probe['view'] = {'mode': mode, 'status': status, 'images': view.get('images'), 'console': view.get('console'),
                                   'failed_requests': view.get('failed_requests'), 'viewports': view.get('viewports'),
                                   'not_run': not_run, 'limits_hit': list(view.get('limits_hit') or [])[:6], 'findings': found[:20]}
        # The evidence of a round that passes is last_probe['view'] (worker_tasks.RoundEvidence reads `browser_check`); a
        # passing VerificationGroup returns the threshold report, so the log of this stage is not kept. The worker's log is.
        for f in found[:8]:
            _LOG.warning('GATE_WARN gate=%s mode=%s %s: %s', VIEW_GATE, mode, f.get('kind'), f.get('message', ''))
        if status != 'OK':
            _LOG.warning('GATE_NOT_RUN gate=%s mode=%s status=%s %s', VIEW_GATE, mode, status, '; '.join(not_run))
            log += '\nGATE_NOT_RUN gate=VIEW mode=%s status=%s %s' % (mode, status, '; '.join(not_run))
            if mode == 'block' and not found:        # a part that did not run is never a pass where the gate blocks
                return 'unverified', log
        return mode, log
