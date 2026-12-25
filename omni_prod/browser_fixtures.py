"""Tiny stdlib web products used to prove the browser check both ways (local
tests and the deploy probe). `feedback_bug=True` reproduces the founder's
library defect: the status message is hidden after its first use and never
shown again. `dead_form=True` has a form whose submit does nothing.
`js_error=True` throws on load."""
from __future__ import annotations

import json

_APP = r'''
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
ITEMS = []
PAGE = """<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>Items</title>
<style>.banner{display:none;padding:8px}.banner.ok{display:block;background:#dfd}</style></head><body>
<div id="banner" class="banner"></div>
<form id="addForm"><label>שם <input id="name" name="name" required></label>
<label>כמות <input id="qty" name="qty" type="number" min="1" max="9" required></label>
<button type="submit">הוסף</button></form>
<ul id="list"></ul>
<script>
%(js_error)s
function show(msg){const b=document.getElementById('banner');%(reset)s b.textContent=msg;b.className='banner ok';
  setTimeout(()=>{b.style.display='none';b.className='banner';},3000);}
async function load(){const r=await fetch('/items');const items=await r.json();
  document.getElementById('list').innerHTML='';for(const it of items){const li=document.createElement('li');li.textContent=it.name+' '+it.qty;document.getElementById('list').append(li);}}
document.getElementById('addForm').addEventListener('submit',async e=>{e.preventDefault();%(dead)s
  const r=await fetch('/items',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name:document.getElementById('name').value,qty:Number(document.getElementById('qty').value)})});
  if(r.ok){show('נוסף');load();}});
load();
</script></body></html>"""
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype):
        b = body.encode("utf-8"); self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/items": return self._send(200, json.dumps(ITEMS), "application/json")
        return self._send(200, PAGE, "text/html; charset=utf-8")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); d = json.loads(self.rfile.read(n) or b"{}")
        ITEMS.append({"name": str(d.get("name", "")), "qty": int(d.get("qty") or 0)})
        return self._send(201, json.dumps(ITEMS[-1]), "application/json")
HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), H).serve_forever()
'''


def fixture_repository(*, feedback_bug: bool = False, dead_form: bool = False, js_error: bool = False,
                       port: int = 8000, persistent: bool = False, stale: bool = False,
                       named: bool = False, toggle: bool = False) -> dict[str, str]:
    """`persistent=True`: the message stays visible and is rewritten with the saved name on every save (production
    2026-11-17, a lead form) -- working feedback. `stale=True`: it stays visible but never changes after the first save
    -- the second save tells the user nothing new. `named=True`: the message names the saved record (with
    `feedback_bug`, the hidden banner's text still changes -- never seen, so never feedback). `toggle=True`: the
    message stays after the first save and the second save HIDES it while rewriting its words."""
    app = _APP % {
        'reset': '' if feedback_bug else "b.style.display='';",
        'dead': 'return;' if dead_form else '',
        'js_error': 'undefinedFunctionCall();' if js_error else '',
    }
    if toggle:
        app = app.replace("b.className='banner ok';", "b.className=(b.className==='banner ok'?'banner':'banner ok');")
    if persistent or stale or toggle:
        app = app.replace("setTimeout(()=>{b.style.display='none';b.className='banner';},3000);", '')
    if persistent or named or toggle:
        app = app.replace("show('נוסף')", "show('נשמר עבור '+document.getElementById('name').value)")
    if stale:
        app = app.replace("show('נוסף')", "(document.getElementById('banner').textContent || show('נשמר'))")
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'],
                'port': port, 'health_path': '/'}
    return {'app.py': app, '.omni/project.json': json.dumps(manifest)}


# --- the customer-view fixtures (gate VIEW, omni_prod/browser_probe) ---------------------------------------------------------------
# One server for both: routes come from `routes.json` (path -> [status, content type, body]); /hero.png, /small.png and /logo.svg
# are always served. `view_fixture_repository` is a small caf\u00e9 site with one defect switch per kind VIEW judges;
# `healthy_site_repository` is one of 17 WORKING sites, each built around a pattern that looks like a defect and is not (a
# carousel, a tab panel, a 401 from a logged-out API call...). A working site must give no finding.
_VIEW_SERVER = r"""
import json, os, struct, zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
ROUTES = json.load(open("routes.json", encoding="utf-8"))
def png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
BIN = {"/hero.png": (png(640, 360, (40, 90, 160)), "image/png"), "/small.png": (png(320, 180, (160, 90, 40)), "image/png"),
       "/logo.svg": (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>', "image/svg+xml")}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode("utf-8"); self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ROUTES: code, ctype, body = ROUTES[path]; return self._send(code, body, ctype)
        if path in BIN: return self._send(200, *BIN[path])
        return self._send(404, "not found", "text/plain")
HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), H).serve_forever()
"""
VIEW_DEFECTS = ('console_error', 'request_404', 'broken_image', 'blank', 'hidden_asset', 'mobile_image', 'lazy_broken',
                'freeze_on_phone')
_HTML = 'text/html; charset=utf-8'


def _view_repo(routes: dict, port: int) -> dict[str, str]:
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': port, 'health_path': '/'}
    return {'app.py': _VIEW_SERVER, 'routes.json': json.dumps(routes, ensure_ascii=False), '.omni/project.json': json.dumps(manifest)}


def _page(body: str, head: str = '', script: str = '') -> str:
    return ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>\u05e7\u05e4\u05d4 \u05d4\u05d2\u05d9\u05e0\u05d4</title>' + head + '</head><body>' + body + '<script>' + script + '</script></body></html>')


_TEXT = '<h1>\u05e7\u05e4\u05d4 \u05d4\u05d2\u05d9\u05e0\u05d4</h1><p>\u05d1\u05d9\u05ea \u05e7\u05e4\u05d4 \u05e9\u05db\u05d5\u05e0\u05ea\u05d9 \u05e2\u05dd \u05de\u05d0\u05e4\u05d9\u05dd \u05d8\u05e8\u05d9\u05d9\u05dd \u05db\u05dc \u05d1\u05d5\u05e7\u05e8, \u05d9\u05e9\u05d9\u05d1\u05d4 \u05d1\u05d7\u05d5\u05e5 \u05d5\u05e7\u05e4\u05d4 \u05d8\u05d5\u05d1.</p>'
_HERO = '<img src="/hero.png" alt="hero" width="640" height="360">'


def view_fixture_repository(*, port: int = 8000, **defects: bool) -> dict[str, str]:
    """A tiny caf\u00e9 site that works. Each keyword in VIEW_DEFECTS switches one defect on; an unknown keyword raises."""
    unknown = set(defects) - set(VIEW_DEFECTS)
    if unknown:
        raise ValueError(f'unknown view defect(s): {sorted(unknown)}')
    on = {k for k, v in defects.items() if v}
    pic = '<img src="%s" alt="hero" width="640" height="360"%s>' % ('/missing-hero.png' if 'broken_image' in on else '/hero.png',
                                                                    ' style="display:none"' if 'hidden_asset' in on else '')
    if 'mobile_image' in on:
        pic = '<picture><source media="(max-width:600px)" srcset="/missing-mobile.png"><img src="/hero.png" alt="hero" width="640" height="360"></picture>'
    if 'lazy_broken' in on:
        pic += '<div style="height:2400px"></div><img src="/missing-gallery.png" loading="lazy" alt="gallery" width="320" height="180">'
    head = '<link rel="stylesheet" href="/missing.css">' if 'request_404' in on else ''
    script = "console.error('boom: missing config');" if 'console_error' in on else ''
    if 'freeze_on_phone' in on:     # a page script that never ends, on a phone width only (the desktop pass of the probe is not the subject)
        script += "if (matchMedia('(max-width:600px)').matches) setTimeout(() => { for (;;) {} }, 400);"
    body = '' if 'blank' in on else _TEXT + pic
    return _view_repo({'/': [200, _HTML, _page(body, head, script)]}, port)


HEALTHY_SITES = ('carousel', 'quantity_buttons', 'tabs', 'modal', 'hash_router', 'logged_out_api', 'hover_overlay', 'canvas_only',
                 'late_content', 'to_top_button', 'external_assets', 'optional_api_404', 'svg_without_size', 'lazy_valid',
                 'reveal_on_scroll', 'picture_and_desktop_only', 'canvas_game')


def healthy_site_repository(name: str, *, port: int = 8000) -> dict[str, str]:
    """One of 16 working sites. Each uses a pattern that a careless rule would call a defect (production and review, 2026-12-20)."""
    if name not in HEALTHY_SITES:
        raise ValueError(f'unknown healthy site {name!r}')
    routes: dict = {}
    head = script = ''
    body = _TEXT + _HERO
    if name == 'carousel':
        body = _TEXT + ('<div class="carousel"><div class="slide"><img src="/hero.png" alt="a" width="640" height="360"></div>'
                        '<div class="slide" style="display:none"><img src="/hero.png" alt="b" width="640" height="360"></div></div>')
    elif name == 'quantity_buttons':
        body = _TEXT + _HERO + ('<div><button type="button" id="m">-</button><input id="q" value="1"><button type="button" id="p">+</button></div>')
        script = "q=document.getElementById('q');p.onclick=()=>q.value=+q.value+1;m.onclick=()=>q.value=Math.max(1,+q.value-1);"
    elif name == 'tabs':
        body = _TEXT + ('<div class="tabs"><button type="button" onclick="t(0)">a</button><button type="button" onclick="t(1)">b</button></div>'
                        '<div class="tab-panel"><img src="/hero.png" alt="a" width="640" height="360"></div>'
                        '<div class="tab-panel" style="display:none"><img src="/small.png" alt="b" width="320" height="180"></div>')
        script = "function t(i){document.querySelectorAll('.tab-panel').forEach((e,j)=>e.style.display=i==j?'block':'none')}"
    elif name == 'modal':
        body = _TEXT + _HERO + ('<button type="button" onclick="m.style.display=\'block\'">open</button>'
                                '<div id="m" class="modal" style="display:none"><img src="/small.png" alt="b" width="320" height="180"></div>')
    elif name == 'hash_router':
        body = '<nav><a href="#/">home</a> <a href="#/about">about</a></nav><main id="v"></main>'
        script = ("function r(){document.getElementById('v').innerHTML=location.hash=='#/about'?'<h1>\u05d0\u05d5\u05d3\u05d5\u05ea</h1><p>\u05d0\u05e0\u05d7\u05e0\u05d5 \u05e4\u05d5\u05ea\u05d7\u05d9\u05dd \u05db\u05dc \u05d9\u05d5\u05dd.</p>'"
                  ":'<h1>\u05e7\u05e4\u05d4</h1><p>\u05d1\u05d9\u05ea \u05e7\u05e4\u05d4 \u05e9\u05db\u05d5\u05e0\u05ea\u05d9 \u05e2\u05dd \u05de\u05d0\u05e4\u05d9\u05dd.</p><img src=\"/hero.png\" alt=\"h\" width=\"640\" height=\"360\">'}"
                  "addEventListener('hashchange',r);r();")
    elif name == 'logged_out_api':
        routes['/api/me'] = [401, 'application/json', '{"error":"not signed in"}']
        script = "fetch('/api/me').then(r=>{if(r.status==401)document.getElementById('who').textContent='\u05d4\u05ea\u05d7\u05d1\u05e8\u05d5'});"
        body = _TEXT + _HERO + '<p id="who"></p>'
    elif name == 'hover_overlay':
        head = '<style>.card .o{opacity:0}.card:hover .o{opacity:1}</style>'
        body = _TEXT + ('<div class="card"><img src="/hero.png" alt="a" width="640" height="360">'
                        '<img class="o" src="/small.png" alt="b" width="320" height="180"></div>')
    elif name == 'canvas_only':
        body = '<canvas id="c" width="600" height="400"></canvas>'
        script = "c=document.getElementById('c').getContext('2d');c.fillStyle='#369';c.fillRect(0,0,600,400);"
    elif name == 'late_content':
        body = '<main id="v"></main>'
        script = "setTimeout(()=>{document.getElementById('v').innerHTML='<h1>\u05e7\u05e4\u05d4</h1><p>\u05d1\u05d9\u05ea \u05e7\u05e4\u05d4 \u05e9\u05db\u05d5\u05e0\u05ea\u05d9 \u05e2\u05dd \u05de\u05d0\u05e4\u05d9\u05dd \u05d8\u05e8\u05d9\u05d9\u05dd.</p>'},1000);"
    elif name == 'to_top_button':
        body = _TEXT + _HERO + '<div style="height:1800px"></div><button type="button" onclick="scrollTo(0,0)">\u05dc\u05de\u05e2\u05dc\u05d4</button>'
    elif name == 'external_assets':
        head = '<link rel="stylesheet" href="https://fonts.example.invalid/css?family=Heebo">'
        body = _TEXT + _HERO + '<img src="https://cdn.example.invalid/partner.png" alt="p" width="200" height="100">'
    elif name == 'optional_api_404':
        routes['/api/optional'] = [404, 'application/json', '{"error":"none"}']
        script = "fetch('/api/optional').then(r=>r.ok?r.json():null);"
    elif name == 'svg_without_size':
        body = _TEXT + _HERO + '<img src="/logo.svg" alt="logo">'
    elif name == 'lazy_valid':
        body = _TEXT + _HERO + '<div style="height:2400px"></div><img src="/small.png" loading="lazy" alt="g" width="320" height="180">'
    elif name == 'reveal_on_scroll':
        head = '<style>.r{opacity:0;transition:opacity .3s}.r.on{opacity:1}</style>'
        body = _TEXT + '<img class="r" src="/hero.png" alt="a" width="640" height="360"><div style="height:1200px"></div>'
        script = "new IntersectionObserver(es=>es.forEach(e=>e.isIntersecting&&e.target.classList.add('on'))).observe(document.querySelector('.r'));"
    elif name == 'canvas_game':
        body = '<canvas id="c" width="200" height="150"></canvas><img id="sprite" src="/hero.png" alt="" style="display:none" width="400" height="300">'
        script = "c=document.getElementById('c').getContext('2d');s=document.getElementById('sprite');c.drawImage(s,0,0,200,150);"
    elif name == 'picture_and_desktop_only':
        head = '<style>.d{display:block}@media(max-width:600px){.d{display:none}}</style>'
        body = _TEXT + ('<picture><source media="(max-width:600px)" srcset="/small.png"><img src="/hero.png" alt="a" width="640" height="360"></picture>'
                        '<img class="d" src="/hero.png" alt="b" width="640" height="360">')
    routes['/'] = [200, _HTML, _page(body, head, script)]
    return _view_repo(routes, port)
