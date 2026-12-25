import os
from http.server import BaseHTTPRequestHandler, HTTPServer
# Clean at 1440 and at 390, broken between them: from 600px the three cards take 300px each and never wrap.
PAGE = """<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font-family:sans-serif;margin:0;padding:16px;color:#1a1a1a;background:#fff}.cards{display:grid;gap:16px}.cards a{display:block;padding:24px;background:#0b57d0;color:#fff}
@media (min-width:600px){.cards{grid-template-columns:repeat(3,300px)}}</style></head>
<body><h1>מאפייה שכונתית</h1><div class="cards"><a href="#a">לחם מחמצת</a><a href="#b">עוגות שמרים</a><a href="#c">מאפים מלוחים</a></div></body></html>"""
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = PAGE.encode(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
HTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
