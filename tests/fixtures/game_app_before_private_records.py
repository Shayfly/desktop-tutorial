import http.server, os, re


class _Part:
    """The bytes start..end of an open file, for a 206: copyfile reads it like a file."""
    def __init__(self, f, left):
        self.f, self.left = f, left
    def read(self, n=-1):
        n = self.left if n is None or n < 0 else min(n, self.left)
        data = self.f.read(n)
        self.left -= len(data)
        return data
    def close(self):
        self.f.close()


class H(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      '.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}

    def log_message(self, *a):
        pass

    def send_head(self):
        # A phone asks a video for a byte range (iOS Safari plays nothing else): 206 with Content-Range, 416 for a range outside the file. No Range, a Range that is not one
        # single bytes range, a directory: exactly what http.server does without this method.
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (self.headers.get('Range') or '').strip())
        path = self.translate_path(self.path)
        if not m or not (m.group(1) or m.group(2)) or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        num = lambda t: min(int(t[:19]) if len(t) < 19 else 10 ** 18, 10 ** 18)          # a number of thousands of digits is a number past the end, not an error
        if m.group(1):
            start, end = num(m.group(1)), (num(m.group(2)) if m.group(2) else size - 1)
        else:
            start, end = max(0, size - num(m.group(2))), size - 1
        if start >= size or start > end or (not m.group(1) and num(m.group(2)) == 0):
            self.send_response(416)
            self.send_header('Content-Range', 'bytes */%d' % size)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return None
        end = min(end, size - 1)
        f = open(path, 'rb')
        f.seek(start)
        self.send_response(206)
        self.send_header('Content-Type', self.guess_type(path))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        self.send_header('Content-Length', str(end - start + 1))
        self.end_headers()
        return _Part(f, end - start + 1)


os.chdir(os.path.dirname(os.path.abspath(__file__)))
http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()
