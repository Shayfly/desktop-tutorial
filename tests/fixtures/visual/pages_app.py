import os
from http.server import BaseHTTPRequestHandler, HTTPServer

# Serves pages/<name>.html from this directory: "/" is pages/index.html, "/menu" is pages/menu.html; any other path is a 404.
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pages')
# A page can tell the server it has loaded (/__mark) and ask whether another visitor opened "/" since (/__scan: "1" or "0"). The check of what the audited page logs
# after the scan began uses it: the scan is the visitor, and the question is answered by the order of requests, not by how long anything took.
STATE = {'marked': False, 'second_visitor': False}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.split('?')[0].strip('/') or 'index'
        if name in ('__mark', '__scan'):
            if name == '__mark':
                STATE['marked'] = True
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()
            self.wfile.write(b'1' if (name == '__scan' and STATE['second_visitor']) else b'0')
            return
        if name == 'index' and STATE['marked']:
            STATE['second_visitor'] = True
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
