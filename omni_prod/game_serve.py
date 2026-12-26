"""The file server of a platform-written game (the app.py of the free game and of the game kit, and the servers their probes play on).

Production incident (the owner's football game, 2026-12-21): `PREVIEW-SMOKE GET /assets/148ai-stage-1.webp answered Content-Type
'application/octet-stream', not image/webp`, five repair rounds in a row, `preview_not_ready`. The platform writes this app.py itself (the model
cannot change it), and `http.server.SimpleHTTPRequestHandler` takes a file's type from the system's /etc/mime.types. The `python:3.11-slim` image has
none, and Python 3.11's own table does not know .webp, so the picture was served as application/octet-stream. The preview smoke is right to refuse
that (a wrong Content-Type is a real defect); the defect was ours, so the server now names the picture types itself and no longer depends on the
image it runs in.
"""
from __future__ import annotations

import http.client
import http.server
import json
import posixpath
from urllib.parse import unquote

IMAGE_TYPES = {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}

# The handler's `extensions_map` for a platform-written server: Python's own table plus the picture types, whatever the system knows.
EXTENSIONS_MAP = {**http.server.SimpleHTTPRequestHandler.extensions_map, **IMAGE_TYPES}

# The app.py the platform writes (standard library only: no install step runs in the sandbox). Kept as one text so the free game and the game kit
# cannot drift apart.
SERVER_APP = ('import http.server, os, re\n\n\nclass _Part:\n'
              '    """The bytes start..end of an open file, for a 206: copyfile reads it like a file."""\n'
              '    def __init__(self, f, left):\n        self.f, self.left = f, left\n'
              '    def read(self, n=-1):\n'
              '        n = self.left if n is None or n < 0 else min(n, self.left)\n'
              '        data = self.f.read(n)\n        self.left -= len(data)\n        return data\n'
              '    def close(self):\n        self.f.close()\n\n\n'
              'class H(http.server.SimpleHTTPRequestHandler):\n'
              '    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,\n'
              "                      '.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}\n\n"
              '    def log_message(self, *a):\n        pass\n\n'
              '    def list_directory(self, path):\n'
              "        self.send_error(404)\n        return None\n\n"
              '    def _private(self):\n'
              "        # The platform's records live beside the game (the request text, model costs, rights and build notes): the owner gets them in the\n"
              "        # downloaded zip, the game's address does not. Judged on the file the address resolves to, so no spelling of the address matters.\n"
              "        rel = os.path.relpath(self.translate_path(self.path), os.getcwd()).replace(os.sep, '/')\n"
              "        top = rel.split('/')[0]\n"
              "        return (top in ('docs', 'rights') or (top.startswith('.') and top != '.')\n"
              "                or rel in ('assets/148ai-asset-manifest.json', 'assets/omni-asset-manifest.json', 'assets/README.md'))\n\n"
              '    def send_head(self):\n'
              "        if self._private():\n            self.send_error(404)\n            return None\n"
              "        # A phone asks a video for a byte range (iOS Safari plays nothing else): 206 with Content-Range, 416 for a range outside the file. No Range, a Range that is not one\n"
              "        # single bytes range, a directory: exactly what http.server does without this method.\n"
              "        m = re.fullmatch(r'bytes=(\\d*)-(\\d*)', (self.headers.get('Range') or '').strip())\n"
              '        path = self.translate_path(self.path)\n'
              "        if not m or not (m.group(1) or m.group(2)) or not os.path.isfile(path):\n            return super().send_head()\n"
              '        size = os.path.getsize(path)\n'
              '        num = lambda t: min(int(t[:19]) if len(t) < 19 else 10 ** 18, 10 ** 18)          # a number of thousands of digits is a number past the end, not an error\n'
              "        if m.group(1):\n            start, end = num(m.group(1)), (num(m.group(2)) if m.group(2) else size - 1)\n"
              "        else:\n            start, end = max(0, size - num(m.group(2))), size - 1\n"
              '        if start >= size or start > end or (not m.group(1) and num(m.group(2)) == 0):\n'
              "            self.send_response(416)\n            self.send_header('Content-Range', 'bytes */%d' % size)\n            self.send_header('Content-Length', '0')\n            self.end_headers()\n            return None\n"
              '        end = min(end, size - 1)\n'
              "        f = open(path, 'rb')\n        f.seek(start)\n"
              "        self.send_response(206)\n        self.send_header('Content-Type', self.guess_type(path))\n        self.send_header('Accept-Ranges', 'bytes')\n"
              "        self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))\n        self.send_header('Content-Length', str(end - start + 1))\n        self.end_headers()\n"
              '        return _Part(f, end - start + 1)\n\n\n'
              'os.chdir(os.path.dirname(os.path.abspath(__file__)))\n'
              "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")


# Games built before SERVER_APP refused the platform's records keep their old app.py, so the preview proxy
# (preview_router) refuses the same addresses for them. The rule below is SERVER_APP's, on the address as that
# server resolves it (SimpleHTTPRequestHandler.translate_path); tests hold both to the same addresses.
_OLD_ASSET_RECORDS = ('assets/148ai-asset-manifest.json', 'assets/omni-asset-manifest.json', 'assets/README.md')
_RECORD_FOLDERS = ('docs', 'rights')


def records_address(target: str) -> bool:
    """Would this request target reach a record or a folder listing, if the product is a game?"""
    path = target.split('?', 1)[0].split('#', 1)[0]
    words = [w for w in posixpath.normpath(unquote(path)).split('/') if w and w not in ('.', '..')]
    if not words:
        return False
    top = words[0]
    return (path.rstrip().endswith('/') or top in _RECORD_FOLDERS or top.startswith('.')
            or '/'.join(words) in _OLD_ASSET_RECORDS)


def _fetch(host: str, port: int, path: str) -> bytes | None:
    """The body of a 200 answer of the running product, else None. OSError when it does not answer."""
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        return response.read(2_000_000) if response.status == 200 else None
    except http.client.HTTPException as exc:
        raise OSError(str(exc)) from exc
    finally:
        conn.close()


def serves_a_game(host: str, port: int) -> bool:
    """Is the running product a game the platform wrote? Asked of the product itself, by the files the two game
    builders always write (gate_replay.game_stage_for reads the same ones). A content site with its own /docs/ page
    has neither. A server that already refuses .omni/ answers False here, and refuses the records itself."""
    if _fetch(host, port, '/game.js') is not None:
        notes = _fetch(host, port, '/.omni/design.json')
        try:
            if notes is not None and json.loads(notes).get('builder') == 'free_game_v1':
                return True
        except (ValueError, AttributeError):
            pass
    definition = _fetch(host, port, '/game.json')
    if definition is None or _fetch(host, port, '/test_game.py') is None:
        return False
    try:
        return isinstance(json.loads(definition), dict)
    except ValueError:
        return False
