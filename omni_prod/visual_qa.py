"""Visual quality engineering (Production Assurance v2 §6; issue #6 P1 "Visual QA").

For each viewport (desktop 1440x900, mobile 390x844 with touch) the product is
started inside the browser sandbox (no network, headless Chromium, the same
start contract as the preview), "/" is opened in its initial (empty) state and
a DOM audit runs. Findings are measured, never inferred from pixels alone:

  no_mobile_viewport mobile: no meta viewport, the phone shows the page zoomed out
  h_overflow        the page scrolls sideways (wider than the viewport)
  offscreen_control a button/link/field lies outside the viewport horizontally
  overlap           two visible controls cover each other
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
import os

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .browser_probe import BROWSER_PROFILE
from .sandbox_script import staged_script

VISUAL_FAILURE_ID = 'VISUAL'
VIEWPORTS = {'desktop': {'width': 1440, 'height': 900, 'mobile': False},
             'mobile': {'width': 390, 'height': 844, 'mobile': True}}
RULES = ('no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'clipped_text', 'small_touch', 'broken_image', 'unnamed_control',
         'unlabelled_field', 'low_contrast', 'tiny_text', 'missing_lang', 'rtl_mismatch', 'positive_tabindex',
         'console_error')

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
    b.close()
srv.terminate()
for e in out["console"][:5]:
    out["findings"].append({"kind": "console_error", "detail": e, "at": ""})
shot = out.pop("screenshot")
if shot:
    print("OMNI_VISUAL_SHOT " + shot)
print("OMNI_VISUAL_QA " + json.dumps(out, ensure_ascii=False))
'''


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
        self.full_page_review = True       # False on a game: OMNI_REVIEW_FULL_PAGE is for a site's pages, a game has one canvas
        self.last_shots = None             # {viewport: screenshot bytes} of the last check (G-APPLE's reviewers read them)
        self.last_full_shots = None        # OMNI_REVIEW_FULL_PAGE=on: every page whole, [{'page', 'viewport', 'image', 'cut'}]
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
            entry = {'status': 'PASS' if not data['findings'] else 'FINDINGS', 'findings': data['findings'][:40],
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
        enforce = enforced_rules()
        self.last_shots = dict(shots)
        self.last_full_shots = None
        blocking = [(v, f) for v, e in viewports.items() for f in e.get('findings', []) if f['kind'] in enforce]
        if status == 'NOT_RUN' and not blocking:       # T4: a viewport that was not inspected verified nothing
            self.last_visual = {'status': 'NOT_RUN', 'mode': 'enforce' if enforce else 'shadow', 'viewports': viewports}
            self.visual_rounds.append({'status': 'NOT_RUN', 'counts': {}})
            why = '; '.join(f"{v}: {e.get('reason')}" for v, e in viewports.items() if e.get('status') == 'NOT_RUN')
            return unverified(VISUAL_FAILURE_ID, why, report.build_log)
        inspected = sum(int(e.get('controls') or 0) + int(e.get('text_elements') or 0) for e in viewports.values())
        if not blocking and inspected == 0 and not any(e.get('findings') for e in viewports.values()):
            self.last_visual = {'status': 'NO_CHECKS', 'mode': 'enforce' if enforce else 'shadow', 'viewports': viewports}
            self.visual_rounds.append({'status': 'NO_CHECKS', 'counts': {}})
            return no_checks(VISUAL_FAILURE_ID, 'no control and no text element was inspected', report.build_log)
        if status == 'PASS' and any(e.get('findings') for e in viewports.values()):
            status = 'FINDINGS'
        self.last_visual = {'status': 'FAIL' if blocking else status, 'mode': 'enforce' if enforce else 'shadow',
                            'enforced_rules': sorted(enforce), 'viewports': viewports}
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
