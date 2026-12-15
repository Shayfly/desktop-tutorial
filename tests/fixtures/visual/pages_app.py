import os
from http.server import BaseHTTPRequestHandler, HTTPServer

# Serves pages/<name>.html from this directory: "/" is pages/index.html, "/menu" is pages/menu.html; any other path is a 404.
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pages')


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.split('?')[0].strip('/') or 'index'
        name = name[:-5] if name.endswith('.html') else name
        path = os.path.join(HERE, name + '.html')
        if '/' in name or not os.path.exists(path):
            self.send_response(404)
            self.end_headers()
            return
        b = open(path, 'rb').read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


HTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
