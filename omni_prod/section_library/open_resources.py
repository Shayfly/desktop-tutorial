"""The open resources the section library ships inside the built site (the owner, 2026-11-30: "כן, אין בעיה עם הסט הזה,
אתה מחבר את הכל"): GSAP with ScrollTrigger for scroll effects, Leaflet for a map, and the two scripts 148AI writes
around them (motion.js, map.js, menu.js, menu.css). Lucide icons and Radix Colors are data, not files a page loads (icons.json, ../radix_colors.json).

Delivery: self-hosted. Each file is vendored at an exact version in vendor/, listed with its sha256 in
vendor/manifest.json, and written into the site's repository under public/assets/ only when the page uses it -- a page
loads no third-party CDN for any of them (fonts stay on Google Fonts, rights_sources.json `google_fonts`). The
hash is checked when a file is read for a build (`site_files`): a vendored file that differs from its manifest raises,
it is never written. The licence of each, read from its official source, is in rights_sources.json `libraries`; the
licence text sits beside the file (vendor/LICENSE.*.txt).

Nothing here falls back: an unknown resource name raises, a missing or altered file raises.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE / 'vendor'
SITE_DIR = 'public/assets/'              # where a built site holds them
HREF = 'assets/'                         # how the page names them (relative: the page is at the site's root)
MANIFEST: dict = json.loads((VENDOR / 'manifest.json').read_text(encoding='utf-8'))
FILES: dict = MANIFEST['files']
# what a page needs for each feature, in load order (scripts are deferred, so order is preserved)
MOTION = ('gsap.min.js', 'ScrollTrigger.min.js', 'motion.js')
MENU_CSS = ('menu.css',)                 # the drawer's style: a link in the head (not in the page's own <style>: the 45,000-character window)
MENU = ('menu.js',)                      # the drawer menu, the header that shrinks and the nav that marks the section on screen
MAP = ('map.js',)                        # leaflet.js and leaflet.css are fetched by map.js when the visitor asks for the map
MAP_LAZY = ('leaflet.js', 'leaflet.css')


class OpenResourceError(ValueError):
    """A vendored file is unknown, missing or not the one the manifest lists."""


def read(name: str) -> str:
    """The text of a vendored file, after its sha256 has been checked against the manifest."""
    if name not in FILES:
        raise OpenResourceError(f'{name!r} is not a vendored file; the manifest lists {sorted(FILES)}')
    data = (VENDOR / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES[name]['sha256']:
        raise OpenResourceError(f'{name} differs from vendor/manifest.json: a vendored file is never edited by hand')
    return data.decode('utf-8')


def script_tags(names: tuple[str, ...]) -> str:
    """Deferred script tags (never render-blocking: perf_blocking_script), same-origin, in the order given."""
    for n in names:
        if not n.endswith('.js'):
            raise OpenResourceError(f'{n!r} is not a script')
        read(n)                         # an altered or unknown file stops the render here
    return ''.join(f'<script src="{HREF}{n}" defer></script>' for n in names)


def style_tags(names: tuple[str, ...]) -> str:
    """Stylesheet links, same-origin, in the order given. An unknown, altered or non-CSS file raises."""
    for n in names:
        if not n.endswith('.css'):
            raise OpenResourceError(f'{n!r} is not a stylesheet')
        read(n)
    return ''.join(f'<link rel="stylesheet" href="{HREF}{n}">' for n in names)


def site_files(html: str) -> dict[str, str]:
    """{path in the built site: text} of every vendored file the page names (a script tag, or the map's lazy files when
    map.js is named). A page that names none gets {}."""
    out = {}
    for n in FILES:
        if f'{HREF}{n}"' in html:
            out[SITE_DIR + n] = read(n)
    if f'{HREF}map.js"' in html:
        for n in MAP_LAZY:
            out[SITE_DIR + n] = read(n)
    return out


def check() -> None:
    """Every manifest file exists and matches; every file in vendor/ is listed (or is a licence text)."""
    for n in FILES:
        read(n)
    stray = sorted(p.name for p in VENDOR.iterdir()
                   if p.name != 'manifest.json' and not p.name.startswith('LICENSE.') and p.name not in FILES)
    if stray:
        raise OpenResourceError(f'files in vendor/ the manifest does not list: {stray}')
    for n, entry in FILES.items():
        if entry.get('licence_file') and not (VENDOR / entry['licence_file']).is_file():
            raise OpenResourceError(f'{n}: licence file {entry["licence_file"]} is missing')


check()
