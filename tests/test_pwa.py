"""Warehouse 135: an app the platform builds installs from the browser (omni_prod/pwa.py).

Real path, no browser here (tests/test_pwa_browser.py runs the same app in real Chromium):
  * the brief is made by the real intake code: discovery.start + requirements_text, compiled by ProductArchitect into the
    BuildContract the worker builds from (its prompt is the approved contract prompt, its Design line the real palette);
  * the transform, the icons (Pillow), the static check and the gate are the module's own;
  * the worker job `_run_live_build_job` runs with the REAL AutonomousProductEngine and the REAL ArchitectAgent,
    GeneratorAgent and RepairAgent; only the model is scripted (the gateway answers each role with fixed JSON) and the
    sandbox has no `_run` here, so the browser check is NOT_RUN and says so;
  * content-only sites are the owner's production rows, read-only (tests/fixtures/site_content_bld_b0eb47a5.json, the
    law firm; tests/fixtures/doors_contract_bc_8ffe6070.json, "148 דלתות", whose brief names ONE colour);
  * the service worker runs in node (a fake of the browser's caches and fetch: what it stores and what it answers);
  * the customer's screen: app.js's own pwaVerified and pwaInstall run in node with the real translations.
No production APP build exists to read: the app below is written for this test (said in the report).
Mutations: tests/negative_controls/pwa_install.json.
"""
from __future__ import annotations

import hashlib
import inspect
import io
import json
import os
import re
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import discovery as d
from omni_prod import pwa as P
from omni_prod.g_apple import contract as C
from omni_prod.product_architect import ProductArchitect
from omni_prod.repository_assets import decode, envelope

ROOT = Path(__file__).resolve().parent.parent
REQUEST = 'אני רוצה מערכת לניהול תורים למספרה שלי, בלי התחברות, הלקוחות ישאירו טלפון. שם העסק: מספרת הדר.'
CREATED = '2026-11-26T00:00:00+00:00'
PORT = 18631


def app_contract(request: str = REQUEST):
    """The BuildContract the worker builds from, made by the real intake path."""
    brief = d.start(request)
    return ProductArchitect().compile(brief.prompt + '\n' + d.requirements_text(brief), project_id='p',
                                      contract_version=1, created_at=CREATED)


CONTRACT = app_contract()
PROMPT = CONTRACT.prompt
DESIGN = C.build(PROMPT)
LAW_FIRM = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))['prompt']
DOORS = json.loads((ROOT / 'tests' / 'fixtures' / 'doors_contract_bc_8ffe6070.json').read_text(encoding='utf-8'))

SCRIPT = r'''
const $ = (s) => document.querySelector(s);
function show(state) {
  for (const el of document.querySelectorAll('[data-state]')) el.hidden = el.dataset.state !== state;
}
async function load() {
  show('loading');
  try {
    const res = await fetch('/api/appointments');
    if (!res.ok) { show('error'); return; }
    const items = await res.json();
    const list = $('#list');
    list.replaceChildren();
    if (items.length === 0) { show('empty'); return; }
    for (const a of items) { const li = document.createElement('li'); li.textContent = `${a.time} ${a.name}`; list.append(li); }
    show('none');
  } catch (err) {
    console.error(err);
    show('error');
  }
}
$('#book').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    const res = await fetch('/api/appointments', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: $('#name').value, time: $('#time').value})});
    $('#saved').textContent = res.ok ? `התור של ${$('#name').value} נשמר.` : 'לא הצלחנו לשמור את התור. נסו שוב.';
    if (res.ok) load();
  } catch (err) {
    $('#saved').textContent = 'אין חיבור, והתור לא נשמר. נסו שוב.';
  }
});
$('#retry').addEventListener('click', load);
load();
'''

PAGE = ('<!doctype html>\n<html lang="he" dir="rtl">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>מספרת הדר | תורים</title>\n'
        '<meta name="description" content="קביעת תור במספרת הדר ורשימת התורים של היום.">\n<style>\n' + DESIGN['css'] + '\n'
        'h1, h2, p, ul, li { margin: 0; padding: 0; }\n'
        'body { margin: 0; background: var(--color-bg); color: var(--color-text); font-family: var(--font-family); }\n'
        'main { max-width: 40rem; margin: 0 auto; padding: var(--space-24); display: grid; gap: var(--space-16); }\n'
        'h1 { font-size: var(--text-32); font-weight: var(--weight-bold); }\n'
        'h2 { font-size: var(--text-24); font-weight: var(--weight-bold); }\n'
        'p, li, label, input, button { font-size: var(--text-16); }\n'
        'form { display: grid; gap: var(--space-8); }\n'
        'input { min-height: 44px; border: 1px solid var(--color-border); border-radius: var(--radius); '
        'padding: 0 var(--space-8); background: var(--color-surface); color: var(--color-text); }\n'
        'button { min-height: 44px; border: 0; border-radius: var(--radius); background: var(--color-primary); '
        'color: var(--color-on-primary); font-weight: var(--weight-bold); cursor: pointer; }\n'
        'button:hover { opacity: 0.9; }\nbutton:active { opacity: 0.8; }\n'
        'button:focus-visible, input:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }\n'
        '[hidden] { display: none; }\n</style>\n</head>\n<body>\n<main>\n<h1>מספרת הדר</h1>\n'
        '<p>קובעים תור בכמה שניות, והתור מופיע ברשימה של היום.</p>\n'
        '<form id="book">\n<label for="name">שם</label>\n<input id="name" name="name" required autocomplete="name">\n'
        '<label for="time">שעה</label>\n<input id="time" name="time" type="time" required>\n'
        '<button type="submit">לקביעת תור</button>\n</form>\n<p id="saved" role="status">אפשר לקבוע תור גם להיום.</p>\n'
        '<h2>התורים של היום</h2>\n<p data-state="loading">טוען את התורים…</p>\n'
        '<div data-state="empty" hidden><p>עוד אין תורים להיום.</p></div>\n'
        '<div data-state="error" role="alert" hidden><p>לא הצלחנו לטעון את התורים. בדקו את החיבור ונסו שוב.</p>'
        '<button type="button" id="retry">נסו שוב</button></div>\n<ul id="list" aria-label="התורים של היום"></ul>\n'
        '</main>\n<script>' + SCRIPT + '</script>\n</body>\n</html>')

# The two routes the PWA rule asks the server for (pwa.RULE); the first answer of the repair test has none of them.
ROUTES = ('FILES = {"/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),\n'
          '         "/sw.js": ("sw.js", "text/javascript")}\n')
NO_ROUTES = 'FILES = {}\n'

SERVER = r'''import json
import logging
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = logging.getLogger("appointments")
LOCK = threading.Lock()
APPOINTMENTS = [{"name": "דנה", "time": "10:00"}, {"name": "יוסי", "time": "11:30"}]
ROOT = os.path.dirname(os.path.abspath(__file__))
#ROUTES#
PAGE = """#PAGE#"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype, cache=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, value):
        return self._send(code, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, name, ctype, cache=None):
        with open(os.path.join(ROOT, name), "rb") as handle:
            return self._send(200, handle.read(), ctype, cache)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/appointments":
                with LOCK:
                    return self._json(200, APPOINTMENTS)
            if path in FILES:
                name, ctype = FILES[path]
                return self._file(name, ctype, "no-cache")
            if path.startswith("/assets/"):
                name = os.path.normpath(path.lstrip("/"))
                if not name.startswith("assets/") or not os.path.isfile(os.path.join(ROOT, name)):
                    return self._send(404, "לא נמצא".encode("utf-8"), "text/plain; charset=utf-8")
                return self._file(name, mimetypes.guess_type(name)[0] or "application/octet-stream")
            return self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        except Exception:
            LOG.exception("GET %s failed", self.path)
            return self._json(500, {"error": "משהו השתבש אצלנו. נסו שוב בעוד רגע."})

    def do_POST(self):
        try:
            if self.path != "/api/appointments":
                return self._json(404, {"error": "אין כתובת כזאת."})
            size = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(size) or b"{}")
            name, time = str(data.get("name", "")).strip(), str(data.get("time", "")).strip()
            if not name or not time:
                return self._json(400, {"error": "צריך שם ושעה."})
            with LOCK:
                APPOINTMENTS.append({"name": name[:40], "time": time[:5]})
            return self._json(201, {"ok": True})
        except Exception:
            LOG.exception("POST %s failed", self.path)
            return self._json(500, {"error": "משהו השתבש אצלנו. נסו שוב בעוד רגע."})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
'''

MANIFEST = json.dumps({'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': PORT,
                       'health_path': '/'})


def server(routes: bool = True, page: str = PAGE) -> str:
    return SERVER.replace('#ROUTES#', ROUTES if routes else NO_ROUTES).replace('#PAGE#', page)


def app(routes: bool = True, page: str = PAGE) -> dict:
    """The model's answer: the server with its page, and the preview contract."""
    return {'app.py': server(routes, page), '.omni/project.json': MANIFEST}


def plan_for(prompt: str = PROMPT) -> P.PwaPlan:
    colours = P.colours_of(SimpleNamespace(), prompt)
    return P.PwaPlan(prompt=prompt, colours=colours)


def built(repo: dict | None = None, prompt: str = PROMPT):
    plan = plan_for(prompt)
    return P.ensure_pwa(app() if repo is None else repo, plan), plan


def png(size, colour=(0, 0, 0, 0), shape=None) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new('RGBA', size, colour)
    if shape:
        ImageDraw.Draw(img).ellipse((10, 10, size[0] - 10, size[1] - 10), fill=shape)
    out = io.BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


def image(repo: dict, path: str):
    from PIL import Image
    return Image.open(io.BytesIO(decode(path, repo[path]))).convert('RGB')


def rgb(colour: str) -> tuple:
    return tuple(int(colour.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4))


def node(js: str):
    done = subprocess.run(['node', '-e', js], capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(f'node exited {done.returncode}: {done.stderr[-1500:]}')
    return json.loads(done.stdout.strip().splitlines()[-1])


class TheManifest(unittest.TestCase):
    def test_an_app_build_gets_a_valid_manifest_from_its_brief(self):
        out, plan = built()
        data = json.loads(out[P.MANIFEST_PATH])
        self.assertEqual(P.manifest_problems(out[P.MANIFEST_PATH]), [])
        self.assertEqual((data['name'], data['short_name'], data['start_url'], data['scope'], data['display']),
                         ('מספרת הדר', 'מספרת הדר', '/', '/', 'standalone'))
        # the colours are the design contract's: what the brief approved (warehouse 105's palette for a hair salon)
        self.assertEqual((data['theme_color'], data['background_color']),
                         (DESIGN['tokens']['--color-primary'], DESIGN['tokens']['--color-bg']))
        self.assertIn(f"primary colour {data['theme_color']}", PROMPT)
        self.assertEqual((data['lang'], data['dir']), ('he', 'rtl'))
        self.assertEqual([(i['src'], i['sizes'], i['type']) for i in data['icons']],
                         [('/assets/148ai-icon-192.png', '192x192', 'image/png'),
                          ('/assets/148ai-icon-512.png', '512x512', 'image/png')])
        self.assertEqual((plan.last['name_source'], plan.last['locale_source']), ('brief', 'page'))

    def test_a_manifest_that_is_not_standalone_or_lacks_an_icon_is_invalid(self):
        out, _ = built()
        data = json.loads(out[P.MANIFEST_PATH])
        for change, expected in ((lambda m: m.update(display='browser'), "display is 'browser', not 'standalone'"),
                                 (lambda m: m['icons'].pop(), 'no 512x512 PNG icon'),
                                 (lambda m: m.pop('theme_color'), 'no theme_color')):
            broken = json.loads(json.dumps(data))
            change(broken)
            self.assertIn(expected, P.manifest_problems(json.dumps(broken)))

    def test_without_a_declared_name_the_page_title_names_the_app(self):
        request = 'אני רוצה מערכת לניהול תורים למספרה שלי, בלי התחברות, הלקוחות ישאירו טלפון.'
        prompt = app_contract(request).prompt
        out, plan = built(prompt=prompt)
        self.assertEqual((json.loads(out[P.MANIFEST_PATH])['name'], plan.last['name_source']), ('מספרת הדר', 'page_title'))

    def test_a_long_name_gets_a_short_name_that_fits_under_the_icon(self):
        self.assertEqual(P.short_name('המספרה של הדר ויוסי ברחוב הרצל'), 'המספרה של')
        self.assertEqual(P.short_name('Supercalifragilistic'), 'Supercalifra')
        self.assertEqual(P.short_name('מספרת הדר'), 'מספרת הדר')

    def test_no_name_at_all_writes_nothing_and_says_so(self):
        request = 'אני רוצה מערכת לניהול תורים למספרה שלי, בלי התחברות, הלקוחות ישאירו טלפון.'
        prompt = app_contract(request).prompt
        out, plan = built(app(page=PAGE.replace('<title>מספרת הדר | תורים</title>\n', '')), prompt=prompt)
        self.assertFalse(set(P.PLATFORM_FILES) & set(out))
        self.assertEqual([f['code'] for f in P.static_findings(out, plan)], ['PWA_NO_NAME'])

    def test_a_brief_that_names_one_colour_takes_it_as_the_theme_and_says_the_background_is_a_default(self):
        # the owner's production contract bc_8ffe6070 ("148 דלתות"): "primary colour #15803d; palette #15803d"
        prompt = DOORS['contract']['prompt']
        with self.assertRaises(C.ContractError):
            C.build(prompt)                                     # no four-colour palette: G-APPLE has no contract
        colours = P.colours_of(SimpleNamespace(), prompt)
        self.assertEqual((colours['theme'], colours['background'], colours['on_theme']), ('#15803d', '#ffffff', '#ffffff'))
        self.assertEqual(colours['background_source'], 'platform default (the brief states one colour)')


class TheIcons(unittest.TestCase):
    def test_without_a_logo_the_icons_are_the_initials_on_the_brand_colour(self):
        out, plan = built()
        self.assertEqual(plan.last['icon_source'], 'initials')
        for size, path in zip(P.ICON_SIZES, P.ICON_PATHS):
            img = image(out, path)
            self.assertEqual(img.size, (size, size))
            self.assertEqual(img.getpixel((0, 0)), rgb(DESIGN['tokens']['--color-primary']))
            self.assertIn(rgb(DESIGN['tokens']['--color-on-primary']), {c for _, c in img.getcolors(1 << 20)})
            self.assertIsNone(P.blank(decode(path, out[path])))
        self.assertEqual(P.initials('מספרת הדר'), 'מה')

    def test_with_the_customers_logo_the_icons_are_the_logo(self):
        from omni_prod.uploaded_assets import logo_transform
        logo = png((300, 200), shape=(29, 78, 216, 255))                     # a blue mark on a transparent ground
        placed = logo_transform(logo, 'image/png', hashlib.sha256(logo).hexdigest())
        plan = plan_for()
        out = P.PwaTransform(placed, plan)(app())                            # the logo transform runs first, as built
        self.assertIn('assets/148ai-logo.png', out)
        self.assertEqual(plan.last['icon_source'], 'logo')
        img = image(out, P.ICON_PATHS[1])
        self.assertEqual(img.getpixel((256, 256)), (29, 78, 216))            # the logo itself, in the middle
        self.assertEqual(img.getpixel((2, 2)), rgb(DESIGN['tokens']['--color-bg']))

    def test_a_logo_in_the_background_colour_goes_on_the_primary_colour(self):
        from omni_prod.uploaded_assets import logo_transform
        logo = png((200, 200), shape=rgb(DESIGN['tokens']['--color-bg']) + (255,))
        plan = plan_for()
        out = P.PwaTransform(logo_transform(logo, 'image/png', hashlib.sha256(logo).hexdigest()), plan)(app())
        self.assertEqual(image(out, P.ICON_PATHS[0]).getpixel((1, 1)), rgb(DESIGN['tokens']['--color-primary']))

    def test_an_empty_logo_is_refused_never_shipped_as_an_empty_icon(self):
        from omni_prod.uploaded_assets import logo_transform
        logo = png((200, 200))                                               # fully transparent
        plan = plan_for()
        out = P.PwaTransform(logo_transform(logo, 'image/png', hashlib.sha256(logo).hexdigest()), plan)(app())
        self.assertFalse(set(P.ICON_PATHS) & set(out))
        found = P.static_findings(out, plan)
        self.assertEqual([f['code'] for f in found], ['PWA_ICON_EMPTY'])
        self.assertIn('empty on both brand colours', found[0]['why'])

    def test_a_blank_icon_in_the_repository_is_refused(self):
        out, plan = built()
        flat = png((512, 512), (200, 30, 90, 255))
        broken = dict(out, **{P.ICON_PATHS[1]: envelope(flat, 'image/png')})
        self.assertEqual(P.blank(flat), 'one colour')
        self.assertEqual(P.blank(png((192, 192))), 'transparent')
        self.assertEqual([f['code'] for f in P.static_findings(broken, plan)], ['PWA_ICON_EMPTY'])
        self.assertEqual(P.static_findings(out, plan), [])

    def test_an_icon_of_the_wrong_size_is_refused(self):
        out, plan = built()
        broken = dict(out, **{P.ICON_PATHS[0]: out[P.ICON_PATHS[1]]})
        self.assertEqual([f['code'] for f in P.static_findings(broken, plan)], ['PWA_ICON_BAD'])

    def test_with_no_font_for_the_letters_the_finding_names_the_fonts_tried(self):
        with mock.patch.object(P, '_FONTS', ('/nonexistent/font.ttf',)):
            out, plan = built()
        self.assertFalse(set(P.PLATFORM_FILES) & set(out))
        [found] = P.static_findings(out, plan)
        self.assertEqual(found['code'], 'PWA_ICON_UNAVAILABLE')
        self.assertIn('/nonexistent/font.ttf: missing', found['why'])


class ThePages(unittest.TestCase):
    def test_every_page_links_the_manifest_and_registers_the_worker(self):
        out, plan = built(dict(app(), **{'static/help.html': '<html lang="he"><head><title>עזרה</title></head>'
                                                              '<body><h1>עזרה</h1></body></html>'}))
        for path in ('app.py', 'static/help.html'):
            self.assertIn('<link rel="manifest" href="/manifest.webmanifest" data-148ai-pwa>', out[path])
            self.assertIn(P.REGISTER, out[path])
            self.assertIn('<link rel="apple-touch-icon" href="/assets/148ai-icon-192.png" data-148ai-pwa>', out[path])
        self.assertIn(f'<meta name="theme-color" content="{plan.theme}" data-148ai-pwa>', out['app.py'])
        compile(out['app.py'], 'app.py', 'exec')
        self.assertEqual(P.ensure_pwa(out, plan), out)                          # after every round: the same files

    def test_a_page_string_that_cannot_take_the_tags_is_left_as_written_and_named(self):
        one_line = 'PAGE = "<html><head><title>מספרת הדר</title></head><body><h1>תורים</h1></body></html>"\n'
        out, plan = built({'app.py': one_line, '.omni/project.json': MANIFEST})
        self.assertEqual(out['app.py'], one_line)
        [found] = P.static_findings(out, plan)
        self.assertEqual(found['code'], 'PWA_PAGE_NOT_LINKED')
        self.assertIn('app.py#1 lacks', found['why'])

    def test_a_page_that_has_its_own_theme_colour_keeps_it(self):
        page = PAGE.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta name="theme-color" content="#000000">')
        out, _ = built(app(page=page))
        self.assertEqual(out['app.py'].count('name="theme-color"'), 1)
        self.assertIn('content="#000000"', out['app.py'])

    def test_a_page_linking_another_manifest_is_named(self):
        page = PAGE.replace('<meta charset="utf-8">', '<meta charset="utf-8"><link rel="manifest" href="/app.json">')
        out, plan = built(app(page=page))
        self.assertEqual([f['code'] for f in P.static_findings(out, plan)], ['PWA_PAGE_NOT_LINKED'])

    def test_the_model_never_reads_the_platform_files_and_a_repair_cannot_drop_them(self):
        plan = plan_for()
        transform = P.PwaTransform(None, plan)
        out = transform(app())
        seen = transform.redact(out)
        self.assertFalse(set(P.PLATFORM_FILES) & set(seen))
        self.assertEqual(transform(seen), out)                                 # rewritten exactly, after any round


class TheServiceWorker(unittest.TestCase):
    """sw.js run in node: what it stores and what it answers (the browser's caches and fetch are the fakes)."""

    HARNESS = r'''
const listeners = {}, stored = [], fetched = [], answered = [], store = new Map();
let offline = false;
globalThis.self = { location: { origin: 'http://app.test' }, addEventListener: (t, f) => { listeners[t] = f; },
                    skipWaiting: async () => {}, clients: { claim: async () => {} } };
const cache = { put: async (url, response) => { stored.push(String(url)); store.set(String(url), response); },
                match: async (url) => store.get(String(url)) };
globalThis.caches = { open: async () => cache, keys: async () => [], delete: async () => true };
globalThis.Request = class { constructor(url, init) { this.url = url; Object.assign(this, init || {}); } };
globalThis.fetch = async (request) => {
  if (offline) throw new TypeError('Failed to fetch');
  fetched.push({ url: String(request.url || request), credentials: request.credentials });
  return new Response('<h1>x</h1>', { status: 200, headers: { 'content-type': 'application/json' } }); };
#SW#
function dispatch(method, url, mode) {
  let responded = null;
  listeners.fetch({ request: { method, url, mode }, respondWith: (p) => { responded = p; } });
  return responded;
}
(async () => {
  const waits = [];
  listeners.install({ waitUntil: (p) => waits.push(p) });
  await Promise.all(waits);
  const installed = stored.slice(), credentials = [...new Set(fetched.map((f) => f.credentials))];
  const events = [['GET', 'http://app.test/api/appointments', 'cors'], ['POST', 'http://app.test/', 'cors'],
                  ['GET', 'http://other.test/x.png', 'no-cors'], ['GET', 'http://app.test/', 'navigate'],
                  ['GET', 'http://app.test/assets/148ai-icon-192.png', 'no-cors'],
                  ['GET', 'http://app.test/static/not-in-shell.css', 'no-cors'],
                  ['GET', 'http://app.test/api/appointments?x=1', 'cors']];
  for (const [method, url, mode] of events) {
    const responded = dispatch(method, url, mode);
    if (responded) await responded;
    answered.push(responded !== null);
  }
  offline = true;                                      // the home screen, with no network
  const shell = dispatch('GET', 'http://app.test/', 'navigate');
  const page = shell ? await shell : null;
  const api = dispatch('GET', 'http://app.test/api/appointments', 'cors');
  console.log(JSON.stringify({ installed, credentials, answered, storedAfter: stored.length,
                               offlineStatus: page ? page.status : null, offlineApiAnswered: api !== null }));
})();
'''

    def run_worker(self, sw: str) -> dict:
        return node(self.HARNESS.replace('#SW#', sw))

    def test_it_stores_the_shell_without_credentials_and_nothing_else_ever(self):
        out, plan = built()
        r = self.run_worker(out[P.SW_PATH])
        self.assertEqual(r['installed'], plan.last['shell'])
        self.assertEqual(r['credentials'], ['omit'])                       # never a signed-in page
        self.assertEqual(r['storedAfter'], len(plan.last['shell']))        # no answer stored after install
        # API GET, POST, another origin: the network only. A navigation and a shell file: answered.
        self.assertEqual(r['answered'], [False, False, False, True, True, False, False])
        # with the network gone: a navigation gets the stored page (200, never an error); an API request is not answered
        self.assertEqual((r['offlineStatus'], r['offlineApiAnswered']), (200, False))

    def test_the_shell_is_the_page_the_manifest_the_icons_and_the_pages_own_files(self):
        page = PAGE.replace('<meta charset="utf-8">', '<meta charset="utf-8"><link rel="stylesheet" href="static/app.css">'
                            '<script src="./app.js"></script><img src="https://cdn.example/x.png" alt="x">'
                            '<img src="/api/photo.png" alt="y">')
        out, plan = built(dict(app(page=page), **{'static/app.css': 'body{}', 'app.js': ''}))
        self.assertEqual(plan.last['shell'], ['/', '/manifest.webmanifest', '/assets/148ai-icon-192.png',
                                              '/assets/148ai-icon-512.png', '/static/app.css', '/app.js'])

    def test_only_the_platforms_worker_is_its_own(self):
        out, _ = built()
        self.assertTrue(P.is_platform_worker(P.SW_PATH, out[P.SW_PATH]))
        self.assertFalse(P.is_platform_worker(P.SW_PATH, 'self.addEventListener("fetch", () => {});'))


class TheDecision(unittest.TestCase):
    def test_an_app_build_gets_it_and_a_content_only_site_does_not(self):
        self.assertEqual(P.decide(PROMPT, P.colours_of(SimpleNamespace(), PROMPT)), (True, 'not_content_only'))
        for prompt in (LAW_FIRM, DOORS['contract']['prompt']):              # the owner's production rows
            self.assertEqual(P.decide(prompt, P.colours_of(SimpleNamespace(), prompt)), (False, 'content_only_site'))
        raw = 'אפליקציה לניהול משמרות לעובדים: התחברות, טבלת משמרות ואישור מנהל.'
        self.assertEqual(P.decide(raw, P.colours_of(SimpleNamespace(), raw)), (False, 'no_design_line'))

    def test_install_on_an_engine(self):
        from omni_prod.autonomous_core import AutonomousProductEngine
        from tests.test_skill_gates import _Arch, _Files, _Sandbox
        for prompt, env, expected in ((PROMPT, {}, 'warn'), (PROMPT, {'OMNI_GATE_PWA': 'block'}, 'block'),
                                      (PROMPT, {'OMNI_GATE_PWA': 'off'}, 'off'), (LAW_FIRM, {}, 'not_applicable')):
            with self.subTest(env=env, expected=expected):
                e = AutonomousProductEngine(architect=_Arch(), generator=_Files({}), repairer=_Files({}),
                                            executor=_Sandbox())
                with mock.patch.dict(os.environ, env):
                    if not env:
                        os.environ.pop('OMNI_GATE_PWA', None)
                    self.assertEqual(P.install(e, prompt=prompt), expected)
                wrapped = isinstance(e.executor, P.PwaExecutor)
                self.assertEqual(wrapped, expected in ('warn', 'block'))
                self.assertEqual(isinstance(getattr(e, 'repository_transform', None), P.PwaTransform), wrapped)
                self.assertEqual(P.report(e)['applies'], expected != 'not_applicable')
        with mock.patch.dict(os.environ, {'OMNI_GATE_PWA': 'maybe'}):
            with self.assertRaises(ValueError):
                P.install(AutonomousProductEngine(architect=_Arch(), generator=_Files({}), repairer=_Files({}),
                                                  executor=_Sandbox()), prompt=PROMPT)


class _Static:
    """The sandbox stage: everything before the PWA check passed. It has no `_run`: nothing can be started here."""

    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import ExecutionReport
        return ExecutionReport(True, (), 'sandbox ok', tests_executed=3)


class TheGate(unittest.TestCase):
    def gate(self, mode, repo=None):
        plan = plan_for()
        out = P.ensure_pwa(app() if repo is None else repo, plan)
        gate = P.PwaExecutor(_Static(), mode, plan)
        return gate, gate.execute(repository=out, spec=None)

    def test_warn_records_and_goes_on(self):
        gate, report = self.gate('warn', {'app.py': 'PAGE = "<html><head><title>x</title></head></html>"\n',
                                          '.omni/project.json': MANIFEST})
        self.assertTrue(report.passed)
        self.assertEqual((gate.last['status'], [f['code'] for f in gate.last['findings']]),
                         ('fail', ['PWA_PAGE_NOT_LINKED']))

    def test_block_fails_the_round_with_what_to_change(self):
        gate, report = self.gate('block', {'app.py': 'PAGE = "<html><head><title>x</title></head></html>"\n',
                                           '.omni/project.json': MANIFEST})
        self.assertFalse(report.passed)
        [failure] = report.failures
        self.assertEqual(failure.acceptance_id, P.ACCEPTANCE_ID)
        self.assertIn('PWA_PAGE_NOT_LINKED', failure.message)
        self.assertIn('triple-quoted string', failure.message)

    def test_a_browser_check_that_cannot_run_is_never_a_pass(self):
        gate, report = self.gate('warn')
        self.assertTrue(report.passed)
        self.assertEqual((gate.last['status'], gate.last['installable']), ('NOT_RUN', False))
        self.assertIn("no sandbox runtime", gate.last['reason'])
        gate, report = self.gate('block')
        self.assertFalse(report.passed)
        self.assertEqual(report.failures[0].acceptance_id, f'{P.ACCEPTANCE_ID}_UNVERIFIED')


def judge_codes(measured: dict) -> list[str]:
    return [f['code'] for f in P.judge(measured)]


class TheJudge(unittest.TestCase):
    """judge() on the measurement of a real Chromium run (tests/fixtures/pwa_probe_measured.json, printed by the probe
    on the good app of tests/test_pwa_browser.py), each case changed in one place."""

    @classmethod
    def setUpClass(cls):
        cls.GOOD = json.loads((ROOT / 'tests' / 'fixtures' / 'pwa_probe_measured.json').read_text(encoding='utf-8'))['measured']

    def changed(self, fn):
        m = json.loads(json.dumps(self.GOOD))
        fn(m)
        return judge_codes(m)

    def test_the_real_measurement_passes(self):
        self.assertEqual(judge_codes(self.GOOD), [])

    def test_offline_that_errors_fails(self):
        def offline_error(m):
            m['offline'] = {'error': 'net::ERR_INTERNET_DISCONNECTED at http://127.0.0.1/', 'status': None,
                            'from_service_worker': None, 'snap': {'title': '', 'text': 0, 'h1': '', 'url': ''}}
        self.assertEqual(self.changed(offline_error), ['PWA_OFFLINE_FAILED'])

    def test_offline_that_shows_another_page_fails(self):
        def other_page(m):
            m['offline']['snap'] = {'title': 'No internet', 'text': 20, 'h1': '', 'url': 'chrome-error://chromewebdata/'}
        self.assertEqual(self.changed(other_page), ['PWA_OFFLINE_FAILED'])

    def test_a_worker_that_is_not_active_fails(self):
        self.assertEqual(self.changed(lambda m: m.update(sw={'registrations': 0, 'ready': False, 'scope': None,
                                                            'script': None, 'state': None, 'controlled': False})),
                         ['PWA_SW_NOT_ACTIVE'])

    def test_installability_errors_fail(self):
        self.assertEqual(self.changed(lambda m: m.update(installability=[{'id': 'manifest-missing-suitable-icon',
                                                                          'arguments': []}])),
                         ['PWA_NOT_INSTALLABLE'])

    def test_a_cached_api_answer_fails_and_the_manifest_does_not(self):
        def api(m):
            m['caches'].append({'cache': 'x', 'url': m['online']['url'] + 'api/appointments',
                                'type': 'application/json; charset=utf-8'})
        self.assertEqual(self.changed(api), ['PWA_API_CACHED'])

    def test_a_manifest_that_is_the_page_fails(self):
        def html(m):
            m['manifest']['data'] = None
            m['manifest']['parse_error'] = 'Line: 1, column: 1, Syntax error.'
            m['fetched']['/manifest.webmanifest'] = {'status': 200, 'type': 'text/html; charset=utf-8', 'bytes': 4000}
        self.assertEqual(self.changed(html), ['PWA_MANIFEST_NOT_SERVED'])

    def test_an_icon_the_browser_sees_as_one_colour_fails(self):
        def flat(m):
            m['icons'][1]['seen']['differ'] = 0
        self.assertEqual(self.changed(flat), ['PWA_ICON_EMPTY'])


class TheRefusal(unittest.TestCase):
    """Condition 5: the refusal of mobile_app says exactly what exists. What it offers is now built: an app that opens
    in the phone's browser with nothing to install and is added to the home screen (an installed web app with an icon,
    verified in a real browser). It promises no store app, and nothing this module does not do."""

    def test_the_mobile_app_refusal_offers_exactly_what_the_platform_builds(self):
        from omni_prod.output_profile import route
        r = route('mobile_app')
        self.assertFalse(r.supported)
        he, en = r.not_yet('he'), r.not_yet('en')
        self.assertIn('עוד לא', he.split('כן:')[0])                         # the store app: not yet
        self.assertIn('not yet', en.split('Yes:')[0])
        self.assertIn('מסך הבית', he.split('כן:')[1])                       # the home screen: yes, and it is real now
        self.assertIn('home screen', en.split('Yes:')[1])
        promised = (he + ' ' + en).lower()
        for more in ('offline', 'בלי אינטרנט', 'without internet', 'notification', 'התראות', 'push'):
            self.assertNotIn(more, promised)                                 # nothing more than the platform builds
        self.assertNotIn('store', en.split('Yes:')[1].lower())
        self.assertNotIn('חנות', he.split('כן:')[1])


class TheCustomerScreen(unittest.TestCase):
    """Condition 4: app.js's own functions in node, with its real translations."""

    APP = ROOT / 'omni_prod' / 'assets' / 'app.js'

    def screen(self, build: dict, lang: str):
        source = self.APP.read_text(encoding='utf-8')
        translations = source[source.index('const T ='):source.index('const LANGS')]
        start = source.index('// Warehouse 135: the built app installs from the browser.')
        block = source[start:source.index('// warehouse 102 (owner, 2026-11-15, narrow scope)', start)]
        js = (translations + block.split('function pwaVerified')[0] +
              f'\nconst S = {{lang: {json.dumps(lang)}}};\nconst t = (k) => (T[S.lang] && T[S.lang][k]) ?? T.en[k] ?? k;\n'
              'const h = (tag, attrs, ...kids) => ({tag, kids: kids.flat().filter((k) => k !== null)});\n'
              'function text(n) { return typeof n === "string" ? n : n.kids.map(text).join("\\n"); }\n'
              'function pwaVerified' + block.split('function pwaVerified')[1] +
              f'\nconst b = {json.dumps(build)};\n'
              'console.log(JSON.stringify({shown: pwaVerified(b), text: pwaVerified(b) ? text(pwaInstall()) : ""}));')
        return node(js)

    def passed(self, **last):
        return {'status': 'ready', 'evidence': {'pwa': {'applies': True, 'last': {'status': 'pass', 'installable': True,
                                                                                    **last}}}}

    def test_the_steps_are_shown_in_hebrew_english_and_arabic_when_the_check_passed(self):
        scripts = {'he': '[֐-׿]', 'en': '[A-Za-z]', 'ar': '[؀-ۿ]'}
        for lang, script in scripts.items():
            with self.subTest(lang=lang):
                seen = self.screen(self.passed(), lang)
                self.assertTrue(seen['shown'])
                lines = seen['text'].split('\n')
                self.assertEqual(len(lines), 5)                              # title, iPhone, Android, computer, offline
                for line in lines:
                    self.assertRegex(line, script)
                if lang != 'en':
                    self.assertNotRegex(seen['text'], '[A-Za-z]')            # no English inside Hebrew or Arabic
        en = self.screen(self.passed(), 'en')['text']
        for device in ('iPhone', 'Android', 'Computer'):
            self.assertIn(device, en)

    def test_never_offered_on_a_promise(self):
        for build in ({'status': 'ready', 'evidence': {}},
                      {'status': 'ready', 'evidence': {'pwa': {'applies': True, 'last': None}}},
                      {'status': 'ready', 'evidence': {'pwa': {'last': {'status': 'NOT_RUN', 'installable': False}}}},
                      {'status': 'ready', 'evidence': {'pwa': {'last': {'status': 'fail', 'installable': False}}}},
                      {'status': 'ready', 'evidence': {'pwa': {'last': {'status': 'pass', 'installable': False}}}}):
            with self.subTest(build=build):
                self.assertFalse(self.screen(build, 'he')['shown'])

    def test_the_build_screen_offers_it_only_on_a_ready_build(self):
        source = self.APP.read_text(encoding='utf-8')
        self.assertIn("  if (status === 'ready' && pwaVerified(b)) msg.append(pwaInstall());\n", source)


def _scripted_gateway(first: dict, repaired: dict | None = None):
    """The model, scripted by role: the architect answers the contract's own spec, the generator the app, the repairer
    the repaired app. Every call is recorded; any other call is an error."""
    from omni_prod.autonomous_agents import _ARCHITECT_SYSTEM, _GENERATOR_SYSTEM, _REPAIR_SYSTEM

    class Gateway:
        accepts_task_tag = False

        def __init__(self):
            self.state = SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0)
            self.events, self.calls = [], []

        def bind_budget(self, ceiling):
            return {'effective_budget_usd': str(ceiling)}

        def complete_json(self, *, system, user, max_tokens=4096, **_):
            role = {_ARCHITECT_SYSTEM: 'architect', _GENERATOR_SYSTEM: 'generator', _REPAIR_SYSTEM: 'repair'}.get(system)
            self.calls.append((role or system[:60], user))
            if role == 'architect':
                return CONTRACT.product_spec.to_dict()
            if role == 'generator':
                return {'files': [{'path': p, 'content': c} for p, c in first.items()]}
            if role == 'repair' and repaired is not None:
                return {'files': [{'path': p, 'content': c} for p, c in repaired.items()]}
            raise AssertionError(f'an unexpected model call: {system[:80]!r}')

        def roles(self):
            return [r for r, _ in self.calls]

    return Gateway()


def run_worker(executor, gateway, env):
    """worker_tasks._run_live_build_job on the contract above, with the real engine and agents."""
    from unittest.mock import MagicMock
    from omni_prod import worker_tasks
    from omni_prod.autonomous_agents import ArchitectAgent, GeneratorAgent, RepairAgent
    from omni_prod.autonomous_core import AutonomousProductEngine
    from tests.test_m495_worker_capabilities import FakeJobs, platform_for
    engine = AutonomousProductEngine(architect=ArchitectAgent(gateway), generator=GeneratorAgent(gateway),
                                     repairer=RepairAgent(gateway), executor=executor, max_repair_rounds=2)
    jobs = FakeJobs(CONTRACT.capability_plan)
    jobs.request.update(prompt=CONTRACT.prompt, build_contract=CONTRACT.to_dict(), build_contract_id=CONTRACT.id,
                        build_contract_fingerprint=CONTRACT.contract_fingerprint, build_contract_binding='BOUND',
                        public_project_id=CONTRACT.project_id)
    workspace = MagicMock()
    workspace.commit.return_value = SimpleNamespace(id='v1', artifact_key='a.zip')
    with mock.patch.dict(os.environ, env):
        for key in ('OMNI_GATE_PWA', 'OMNI_SITE_LIBRARY'):
            if key not in env:
                os.environ.pop(key, None)
        status = worker_tasks._run_live_build_job(
            'bld_pwa', jobs=jobs, platform=platform_for(CONTRACT.capability_plan), workspace=workspace,
            components_factory=lambda: (engine, gateway),
            quality_fn=lambda **kw: SimpleNamespace(passed=True, score=100, minimum_score=80, blockers=(),
                                                    to_dict=lambda: {}),
            security_fn=lambda repo: SimpleNamespace(passed=True, findings=(), to_dict=lambda: {}))
    final = jobs.transitions[-1]
    committed = workspace.commit.call_args.kwargs['repository'] if workspace.commit.called else None
    return status, final, committed, engine


class TheWorker(unittest.TestCase):
    def test_the_worker_installs_it_after_the_design_contract_and_records_it(self):
        from omni_prod import rehearsal, worker_tasks
        src = inspect.getsource(worker_tasks._run_live_build_job)
        self.assertLess(src.index('build_prompt = install_apple_gate(engine'), src.index('install_pwa(engine, prompt=prompt)'))
        self.assertLess(src.index('install_pwa(engine, prompt=prompt)'), src.index('engine.build(build_prompt)'))
        self.assertIn("evidence['pwa'] = pwa_report(engine)", src)
        rsrc = inspect.getsource(rehearsal.run)
        self.assertLess(rsrc.index("report['pwa_installed'] = install_pwa(engine, prompt=prompt)"),
                        rsrc.index('result = engine.build(prompt)'))
        self.assertIn("report['pwa'] = pwa_report(engine)", rsrc)

    def test_an_app_build_on_the_real_worker_path_commits_the_files_and_says_the_browser_check_did_not_run(self):
        gateway = _scripted_gateway(app())
        status, final, committed, engine = run_worker(_Static(), gateway, {'OMNI_RELEASE_POLICY': 'shadow'})
        self.assertEqual(status, 'ready', final.get('error_message'))
        self.assertEqual(gateway.roles(), ['architect', 'generator'])
        # the rule reached the model through the spec, before it wrote the server
        spec = json.loads(gateway.calls[1][1])
        self.assertIn(P.REQUIREMENT, [r['id'] for r in spec['requirements']])
        for path in P.PLATFORM_FILES:
            self.assertIn(path, committed)
        self.assertIn(P.REGISTER, committed['app.py'])
        evidence = final['evidence_json']['pwa']
        self.assertEqual((evidence['applies'], evidence['why'], evidence['mode'], evidence['rule_carried']),
                         (True, 'not_content_only', 'warn', True))
        self.assertEqual((evidence['files']['name'], evidence['files']['icon_source']), ('מספרת הדר', 'initials'))
        self.assertEqual((evidence['last']['status'], evidence['last']['installable']), ('NOT_RUN', False))
        parts = json.loads(committed['.148ai/parts.json']) if '.148ai/parts.json' in committed else None
        if parts is not None:                                     # the ledger names the platform's files as its own
            self.assertNotIn(P.ICON_PATHS[0], [u['path'] for u in parts['unresolved']])

    def test_the_part_ledger_names_the_files_as_the_platforms(self):
        from omni_prod.part_ledger import customer_view, ledger
        out, _ = built()
        view = customer_view(ledger(out))
        self.assertFalse([u for u in view['unresolved'] if u['path'] in P.PLATFORM_FILES])
        code = {i['path']: i['origin'] for i in view['parts']['code']['items']}
        self.assertEqual((code['manifest.webmanifest'], code['sw.js'], code['app.py']),
                         ('platform_fixed', 'platform_fixed', 'ai_written'))
        images = {i['path']: (i['origin'], i['drawn_from']) for i in view['parts']['images']['items']}
        self.assertEqual(images, {p: ('platform_rendered', 'initials') for p in P.ICON_PATHS})

    def test_app_states_does_not_judge_the_platforms_worker_as_a_screen(self):
        from omni_prod import app_states as A
        out, _ = built()
        result = A.check(out)
        self.assertEqual((result['status'], result['findings']), ('pass', []))
        self.assertNotIn('sw.js', json.dumps(result['screens']))


if __name__ == '__main__':
    unittest.main()
