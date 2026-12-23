"""The file server of a platform-written game (the app.py of the free game and of the game kit, and the servers their probes play on).

Production incident (the owner's football game, 2026-12-21): `PREVIEW-SMOKE GET /assets/148ai-stage-1.webp answered Content-Type
'application/octet-stream', not image/webp`, five repair rounds in a row, `preview_not_ready`. The platform writes this app.py itself (the model
cannot change it), and `http.server.SimpleHTTPRequestHandler` takes a file's type from the system's /etc/mime.types. The `python:3.11-slim` image has
none, and Python 3.11's own table does not know .webp, so the picture was served as application/octet-stream. The preview smoke is right to refuse
that (a wrong Content-Type is a real defect); the defect was ours, so the server now names the picture types itself and no longer depends on the
image it runs in.
"""
from __future__ import annotations

import http.server

IMAGE_TYPES = {'.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}

# The handler's `extensions_map` for a platform-written server: Python's own table plus the picture types, whatever the system knows.
EXTENSIONS_MAP = {**http.server.SimpleHTTPRequestHandler.extensions_map, **IMAGE_TYPES}

# The app.py the platform writes (standard library only: no install step runs in the sandbox). Kept as one text so the free game and the game kit
# cannot drift apart.
SERVER_APP = ('import http.server, os\n\n\nclass H(http.server.SimpleHTTPRequestHandler):\n'
              '    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,\n'
              "                      '.webp': 'image/webp', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}\n\n"
              '    def log_message(self, *a):\n        pass\n\n\n'
              'os.chdir(os.path.dirname(os.path.abspath(__file__)))\n'
              "http.server.ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8000'))), H).serve_forever()\n")
