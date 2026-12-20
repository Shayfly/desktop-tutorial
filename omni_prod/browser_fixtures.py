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


# --- the customer-view fixtures (gate VIEW, omni_prod/browser_probe): a small multi-page product with one switch per defect ---
_VIEW_APP = r'''
import json, os, struct, zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
FLAGS = json.loads(@FLAGS@)
def png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
LOGO = png(240, 140, (40, 90, 160))
def page():
    img_src = "/missing-hero.png" if FLAGS.get("broken_image") else "/hero.png"
    img_css = "display:none" if FLAGS.get("hidden_asset") else ""
    link = "/missing-page" if FLAGS.get("broken_link") else "/about"
    anchor = "#nowhere" if FLAGS.get("broken_anchor") else "#contact"
    pic = '<img src="%s" alt="חזית בית הקפה" width="240" height="140" style="%s">' % (img_src, img_css)
    if FLAGS.get("mobile_image"):
        pic = ('<picture><source media="(max-width:600px)" srcset="/missing-mobile.png"><img src="/hero.png" alt="חזית בית הקפה" width="240" height="140"></picture>')
    if FLAGS.get("lazy_broken"):
        pic += '<div style="height:2400px"></div><img src="/missing-gallery.png" loading="lazy" alt="גלריה" width="240" height="140">'
    js = ""
    if FLAGS.get("console_error"): js += "console.error('boom: missing config');"
    if FLAGS.get("request_404"): js += "fetch('/api/nothing');"
    btn = ("document.getElementById('menu').addEventListener('click',()=>{});" if FLAGS.get("dead_button") else
           "document.getElementById('menu').addEventListener('click',()=>{document.getElementById('nav').classList.toggle('open');});")
    cover = '<div style="position:fixed;inset:0;z-index:99;background:transparent"></div>' if FLAGS.get("covered_button") else ""
    body = ("" if FLAGS.get("blank") else """
<header><button id="menu" type="button">תפריט</button><nav id="nav"><a href="%(link)s">אודות</a> <a href="%(anchor)s">צור קשר</a></nav></header>
<main><h1>קפה הגינה</h1><p>בית קפה שכונתי עם מאפים טריים כל בוקר, ישיבה בחוץ וקפה טוב.</p>
%(pic)s
<section id="contact"><h2>צור קשר</h2><p>רחוב הדגל 3, תל אביב</p></section></main>""" % {"link": link, "anchor": anchor, "pic": pic})
    return ("<!doctype html><html lang=\"he\" dir=\"rtl\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>קפה הגינה</title><style>#nav{display:block}#nav.open a{font-weight:700}body{font-family:sans-serif}</style></head><body>"
            + body + cover + "<script>" + js + btn + "</script></body></html>")
ABOUT = "<!doctype html><html lang='he'><head><meta charset='utf-8'><title>אודות</title></head><body><h1>אודות</h1><p>אנחנו פותחים כל יום משבע בבוקר.</p><a href='/'>חזרה</a></body></html>"
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode("utf-8"); self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/hero.png": return self._send(200, LOGO, "image/png")
        if path == "/about": return self._send(200, ABOUT, "text/html; charset=utf-8")
        if path == "/": return self._send(200, page(), "text/html; charset=utf-8")
        return self._send(404, "not found", "text/plain")
HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), H).serve_forever()
'''
VIEW_DEFECTS = ('console_error', 'request_404', 'broken_image', 'broken_link', 'broken_anchor', 'dead_button',
                'covered_button', 'blank', 'hidden_asset', 'mobile_image', 'lazy_broken')


def view_fixture_repository(*, port: int = 8000, **defects: bool) -> dict[str, str]:
    """A tiny café site with working links, a working menu button and a loading picture. Each keyword in VIEW_DEFECTS
    switches one defect on; an unknown keyword raises (no silent default)."""
    unknown = set(defects) - set(VIEW_DEFECTS)
    if unknown:
        raise ValueError(f'unknown view defect(s): {sorted(unknown)}')
    app = _VIEW_APP.replace('@FLAGS@', repr(json.dumps({k: bool(v) for k, v in defects.items()})))
    manifest = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'],
                'port': port, 'health_path': '/'}
    return {'app.py': app, '.omni/project.json': json.dumps(manifest)}
