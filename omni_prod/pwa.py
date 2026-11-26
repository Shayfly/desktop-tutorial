"""An app the platform builds installs from the browser (warehouse 135; the owner released it 2026-11-23).

The refusal of `mobile_app` already offers "an app that opens on the phone ... and can be added to the home screen".
Without a web app manifest and a service worker that is only a bookmark. Here the platform writes, after generation and
after every repair (the repository transform, like the logo and the right-to-left rule), on every APP build -- the same
test app_states decides with: an approved content-only site is not an app:

  manifest.webmanifest   name and short_name from the brief (its one declared business name, else the page's own
                         <title>), start_url and scope "/", display "standalone", theme_color = the design contract's
                         --color-primary and background_color = its --color-bg (g_apple/contract.py: the colours the
                         brief approved; a brief that names one colour gives the theme, and the background is white,
                         said as the platform's default), dir and lang as the page declares them (else from the
                         request's script), and two icons, 192 and 512 px PNG;
  the icons              drawn from the customer's logo when the brief carries one (the logo file the logo transform
                         put in the repository), else from the initials of the name; an icon that comes out empty (one
                         colour, or transparent) is refused, never shipped;
  sw.js                  a service worker that keeps the shell (/, the manifest, the icons and the page's own static
                         files, fetched WITHOUT credentials so no signed-in page is stored) and answers a navigation
                         from that shell when the network is gone. Nothing else is ever stored: an API answer, any
                         non-GET request, any request to another origin and any file outside the shell go to the network
                         only. There is no runtime caching at all, so no answer with a user's data can be kept;
  the page               a manifest link, theme-color, apple-touch-icon and the one-line registration script, added to
                         every page (an .html file, or a page in a Python string if the file still compiles).

The generator is told, through the spec, to serve GET /manifest.webmanifest and GET /sw.js from those files (the icons
are served like every file under assets/). Then the gate checks, in a real browser (the sandbox's browser profile,
Chromium through Playwright, a persistent profile so Chromium judges installability as it would for a visitor): the page
links a manifest and the manifest loads and is valid; each icon is served, decodes at its size and is not empty; the
service worker is registered, active and controls the page; Chromium's own installability check
(Page.getInstallabilityErrors over CDP) reports no error; a NEW tab opened with the network off shows the home page
(the same title and its text) -- the cold start from the home screen; and the caches hold no /api/ answer and no JSON.

A new gate enters at warn (the owner's rule 4, skill_units/gate.py CALIBRATING): its findings are in the log and the
build evidence of every app build, and the customer is offered the install instructions only when this check PASSED
(app.js reads evidence.pwa). OMNI_GATE_PWA=block makes every finding a repairable failure of the round.

Loud, never silent: no name, no Design line, no font for the initials, an icon that comes out empty -- each is a
finding with its reason, and the evidence says why the files were or were not written.
"""
from __future__ import annotations

import hashlib
import html as _html
import io
import json
import logging
import re
from dataclasses import replace

from .autonomous_core import AcceptanceFailure, ExecutionReport
from .sandbox_script import staged_script

GATE = 'PWA'
ACCEPTANCE_ID = 'gate-PWA'
REQUIREMENT = 'PWA-SERVE'
MANIFEST_PATH = 'manifest.webmanifest'
SW_PATH = 'sw.js'
ICON_SIZES = (192, 512)
SHORT_NAME_MAX = 12             # what a home screen shows under the icon without cutting it
SHELL_MAX = 30                  # files the service worker keeps: the shell, never the whole site
WALL_SECONDS = 90               # the probe's own bound inside the sandbox
CACHE_PREFIX = '148ai-shell-'
MARK = 'data-148ai-pwa'
_LOG = logging.getLogger(__name__)


def icon_path(size: int) -> str:
    from .repository_assets import asset_path
    return asset_path('icon', size, 'image/png')          # assets/148ai-icon-192.png


ICON_PATHS = tuple(icon_path(s) for s in ICON_SIZES)
PLATFORM_FILES = (MANIFEST_PATH, SW_PATH) + ICON_PATHS


class IconError(ValueError):
    """An icon could not be drawn (PWA_ICON_UNAVAILABLE), or came out empty (PWA_ICON_EMPTY). The icons are not
    written; the gate says why."""

    def __init__(self, message: str, code: str = 'PWA_ICON_UNAVAILABLE'):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------------------------------------------ names

_TITLE = re.compile(r'<title\b[^>]*>(.*?)</title\s*>', re.I | re.S)
_TITLE_SPLIT = re.compile(r'\s+[|–—\-·:]\s+|\s*\|\s*')
_HTML_TAG = re.compile(r'<html\b([^>]*)>', re.I)
_ATTR = r'\b{}\s*=\s*["\']?([A-Za-z-]{{2,12}})'


def _text(fragment: str) -> str:
    return re.sub(r'\s+', ' ', _html.unescape(re.sub(r'<[^>]+>', ' ', fragment or ''))).strip()


def brief_name(prompt: str) -> str | None:
    """The ONE business name the request declares (fact_canon: a "שם העסק:" / "business name:" line), else None."""
    from .fact_canon import build_canon
    names = sorted(build_canon(prompt or '').values('name'))
    return names[0] if len(names) == 1 else None


def page_title_name(pages: list[tuple[str, str]]) -> str | None:
    """The product's name as its own page states it: the first part of the first page's <title>."""
    for _, page in pages:
        m = _TITLE.search(page)
        if not m:
            continue
        title = _text(m.group(1))
        first = _TITLE_SPLIT.split(title, maxsplit=1)[0].strip() if title else ''
        if first:
            return first[:60]
    return None


def short_name(name: str) -> str:
    """The name itself when it fits under an icon, else its first words that fit, else its first characters."""
    name = ' '.join(name.split())
    if len(name) <= SHORT_NAME_MAX:
        return name
    out = ''
    for word in name.split(' '):
        candidate = (out + ' ' + word).strip()
        if len(candidate) > SHORT_NAME_MAX:
            break
        out = candidate
    return out or name[:SHORT_NAME_MAX].strip()


def initials(name: str) -> str:
    """Up to two letters (or digits): the first of each of the name's first two words."""
    out = []
    for word in name.split():
        ch = next((c for c in word if c.isalnum()), '')
        if ch:
            out.append(ch.upper())
        if len(out) == 2:
            break
    return ''.join(out)


def page_locale(pages: list[tuple[str, str]], prompt: str) -> tuple[str | None, str | None, str]:
    """(lang, dir, source): what the page's <html> declares; else the request's script (Hebrew/Arabic: rtl); else
    nothing (the manifest then has neither -- never a guess)."""
    for _, page in pages:
        m = _HTML_TAG.search(page)
        if not m:
            continue
        lang = re.search(_ATTR.format('lang'), m.group(1), re.I)
        direction = re.search(r'\bdir\s*=\s*["\']?(rtl|ltr|auto)', m.group(1), re.I)
        if lang or direction:
            d = direction.group(1).lower() if direction else None
            return (lang.group(1).lower() if lang else None), d, 'page'
    from .page_locale import rtl_language
    lang = rtl_language(prompt)
    if lang:
        return lang, 'rtl', 'request'
    return None, None, 'none'


# ------------------------------------------------------------------------------------------------------------ icons

_FONTS = ('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',            # Latin, Hebrew, Arabic (Dockerfile)
          '/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf',
          '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',    # Latin, Hebrew
          '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf')
_NOTDEF = '\U0010fffd'          # a code point no font maps: what a missing letter renders as
_RTL = re.compile('[֐-ࣿ]')


def _hex_rgb(colour: str) -> tuple[int, int, int]:
    h = colour.lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    if not re.fullmatch(r'[0-9a-fA-F]{6}', h):
        raise IconError(f'not a hex colour: {colour!r}')
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _font_for(text: str, size: int):
    from PIL import ImageFont
    tried = []
    for path in _FONTS:
        try:
            font = ImageFont.truetype(path, size)
        except OSError:
            tried.append(f'{path}: missing')
            continue
        missing = font.getmask(_NOTDEF)
        notdef = (missing.size, bytes(missing))
        if all((font.getmask(ch).size, bytes(font.getmask(ch))) != notdef for ch in text):
            return font
        tried.append(f'{path}: no glyph for {text!r}')
    raise IconError(f'no font on this machine has the letters {text!r} ({"; ".join(tried)})')


def blank(png: bytes) -> str | None:
    """Why this icon is empty ('transparent', 'one colour'), or None when it shows something. An icon is empty when
    fewer than 1% of its pixels differ visibly (more than 24 in a channel) from its top-left pixel."""
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(png))
        img.load()
    except Exception as exc:
        return f'not an image ({type(exc).__name__})'
    rgba = img.convert('RGBA')
    alpha = rgba.getchannel('A')
    if alpha.getextrema()[1] < 16:
        return 'transparent'
    rgb = Image.alpha_composite(Image.new('RGBA', rgba.size, (255, 255, 255, 255)), rgba).convert('RGB')
    ref = rgb.getpixel((0, 0))
    data = rgb.tobytes()
    differ = sum(1 for i in range(0, len(data), 3)
                 if max(abs(data[i] - ref[0]), abs(data[i + 1] - ref[1]), abs(data[i + 2] - ref[2])) > 24)
    if differ < (rgb.width * rgb.height) / 100:
        return 'one colour'
    return None


def _png(img) -> bytes:
    out = io.BytesIO()
    img.save(out, format='PNG', optimize=True)
    return out.getvalue()


def logo_icon(logo: bytes, size: int, background: str, alternate: str) -> bytes:
    """The customer's logo, whole and upright, inside a square of the brand's background colour (72% of the side, so
    a launcher's round mask never cuts it). A logo that disappears on the background is put on the primary colour; one
    that is empty on both is refused."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 60_000_000
    try:
        mark = Image.open(io.BytesIO(logo))
        mark.load()
    except Exception as exc:
        raise IconError(f'the logo could not be read as an image ({type(exc).__name__})') from exc
    mark = ImageOps.exif_transpose(mark).convert('RGBA')
    box = int(size * 0.72)
    mark.thumbnail((box, box), Image.Resampling.LANCZOS)
    if mark.width > box or mark.height > box or not mark.width or not mark.height:
        raise IconError('the logo could not be fitted into the icon')
    for colour in (background, alternate):
        canvas = Image.new('RGBA', (size, size), _hex_rgb(colour) + (255,))
        canvas.alpha_composite(mark, ((size - mark.width) // 2, (size - mark.height) // 2))
        png = _png(canvas.convert('RGB'))
        if blank(png) is None:
            return png
    raise IconError('the logo is empty on both brand colours (it does not show on the icon)', 'PWA_ICON_EMPTY')


def initials_icon(letters: str, size: int, background: str, foreground: str) -> bytes:
    """The name's initials in the contract's on-primary colour on its primary colour."""
    from PIL import Image, ImageDraw
    if not letters:
        raise IconError('the name has no letter to draw')
    font = _font_for(letters, int(size * (0.5 if len(letters) == 1 else 0.4)))
    drawn = letters[::-1] if _RTL.search(letters) else letters      # basic layout draws left to right
    canvas = Image.new('RGB', (size, size), _hex_rgb(background))
    draw = ImageDraw.Draw(canvas)
    left, top, right, bottom = draw.textbbox((0, 0), drawn, font=font)
    draw.text(((size - (right - left)) / 2 - left, (size - (bottom - top)) / 2 - top), drawn, font=font,
              fill=_hex_rgb(foreground))
    png = _png(canvas)
    why = blank(png)
    if why:
        raise IconError(f'the initials {letters!r} came out {why} on the icon', 'PWA_ICON_EMPTY')
    return png


# ------------------------------------------------------------------------------------------------------------ files

def manifest(*, name: str, short: str, theme: str, background: str, lang: str | None, direction: str | None) -> dict:
    out = {'name': name, 'short_name': short, 'start_url': '/', 'scope': '/', 'display': 'standalone',
           'theme_color': theme, 'background_color': background,
           'icons': [{'src': '/' + icon_path(s), 'sizes': f'{s}x{s}', 'type': 'image/png', 'purpose': 'any'}
                     for s in ICON_SIZES]}
    if lang:
        out['lang'] = lang
    if direction:
        out['dir'] = direction
    return out


SW_HEAD = '// 148AI service worker (warehouse 135)'
_SW = r'''// 148AI service worker (warehouse 135), written by the platform: do not edit. The shell opens without a network;
// nothing else is ever stored -- an API answer, a request that is not GET, another origin and any file outside the
// shell always go to the network.
const CACHE = '#CACHE#';
const SHELL = #SHELL#;

function fresh(url) {
  // without credentials: the stored shell is what anyone gets, never a signed-in page
  return fetch(new Request(url, { credentials: 'omit', cache: 'reload' })).then((response) => {
    if (!response.ok) throw new Error('148AI shell: ' + url + ' answered ' + response.status);
    if (!response.redirected) return response;
    return response.blob().then((body) => new Response(body, { status: response.status, statusText: response.statusText, headers: response.headers }));
  });
}

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE)
    .then((cache) => Promise.all(SHELL.map((url) => fresh(url).then((response) => cache.put(url, response)))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key.startsWith('#PREFIX#') && key !== CACHE).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.open(CACHE)
      .then((cache) => cache.match('/'))
      .then((shell) => shell || Response.error())));
    return;
  }
  if (SHELL.includes(url.pathname) && !url.search) {
    event.respondWith(caches.open(CACHE).then((cache) => cache.match(url.pathname)).then((hit) => hit || fetch(request)));
  }
});
'''


def is_platform_worker(path: str, text) -> bool:
    """The service worker this module wrote (at its path, with its first line), not one a model wrote."""
    return path == SW_PATH and isinstance(text, str) and text.startswith(SW_HEAD)


def service_worker(shell: list[str], version: str) -> str:
    return (_SW.replace('#CACHE#', CACHE_PREFIX + version).replace('#PREFIX#', CACHE_PREFIX)
            .replace('#SHELL#', json.dumps(shell)))


REGISTER = f"<script {MARK}>'serviceWorker' in navigator && navigator.serviceWorker.register('/sw.js').catch(console.error)</script>"
_HAS_MANIFEST = re.compile(r'<link\b[^>]*\brel\s*=\s*["\']?manifest\b[^>]*>', re.I)
_MANIFEST_HREF = re.compile(r'\bhref\s*=\s*["\']?(?:\.?/)?manifest\.webmanifest\b', re.I)
_HAS_REGISTER = re.compile(r'serviceWorker\s*\.\s*register\s*\(\s*["\'](?:\.?/)?sw\.js["\']')
_HAS_THEME = re.compile(r'<meta\b[^>]*\bname\s*=\s*["\']?theme-color\b', re.I)
_HAS_TOUCH = re.compile(r'<link\b[^>]*\brel\s*=\s*["\']?apple-touch-icon\b', re.I)
_HEAD_CLOSE = re.compile(r'</head\s*>', re.I)
_HEAD_OPEN = re.compile(r'<head\b[^>]*>', re.I)
_TEST_FILE = re.compile(r'(?:^|/)(?:tests?/|test_[^/]*\.py$)|\.test\.[a-z]+$', re.I)
_DOC = re.compile(r'(?:<!doctype html[^>]*>\s*)?<html\b.*?</html\s*>', re.S | re.I)


def head_tags(page: str, theme: str) -> str:
    """The tags this page lacks ('' when it has them all)."""
    add = []
    if not _HAS_MANIFEST.search(page):
        add.append(f'<link rel="manifest" href="/{MANIFEST_PATH}" {MARK}>')
    if not _HAS_THEME.search(page):
        add.append(f'<meta name="theme-color" content="{theme}" {MARK}>')
    if not _HAS_TOUCH.search(page):
        add.append(f'<link rel="apple-touch-icon" href="/{ICON_PATHS[0]}" {MARK}>')
    if not _HAS_REGISTER.search(page):
        add.append(REGISTER)
    return ''.join(add)


def linked(page: str) -> list[str]:
    """What a page lacks for the browser to find the app: [] when it links the manifest and registers /sw.js."""
    lacks = []
    tag = _HAS_MANIFEST.search(page)
    if not tag or not _MANIFEST_HREF.search(tag.group(0)):
        lacks.append(f'<link rel="manifest" href="/{MANIFEST_PATH}">')
    if not _HAS_REGISTER.search(page):
        lacks.append("navigator.serviceWorker.register('/sw.js')")
    return lacks


def _with_tags(page: str, theme: str) -> str:
    add = head_tags(page, theme)
    if not add:
        return page
    close = _HEAD_CLOSE.search(page)
    if close:
        return page[:close.start()] + add + page[close.start():]
    opening = _HEAD_OPEN.search(page)
    if opening:
        return page[:opening.end()] + add + page[opening.end():]
    return page                                   # no <head>: left as written; the static check names the page


def pages_of(repo: dict) -> list[tuple[str, str]]:
    """(path, page) of every served page: .html files and the pages inside Python strings (skill_units.gate.pages)."""
    out = []
    for path, text in sorted(repo.items()):
        if not isinstance(text, str) or _TEST_FILE.search(path) or path in PLATFORM_FILES:
            continue
        if path.lower().endswith(('.html', '.htm')):
            out.append((path, text))
        elif path.endswith('.py'):
            out.extend((f'{path}#{i + 1}', m.group()) for i, m in enumerate(_DOC.finditer(text)))
    return out


_STATIC_REF = re.compile(r'''<(?:link|script|img)\b[^>]*\b(?:href|src)\s*=\s*["']([^"'<>\s]+)["']''', re.I)
_STATIC_EXT = re.compile(r'\.(?:css|js|mjs|png|jpe?g|webp|svg|gif|ico|woff2?)$', re.I)


def shell_of(repo: dict) -> list[str]:
    """The URLs the service worker keeps: /, the manifest, the icons, then each same-origin static file the pages load
    (a stylesheet, a script, an image), in page order, bounded."""
    shell = ['/', '/' + MANIFEST_PATH] + ['/' + p for p in ICON_PATHS]
    for _, page in pages_of(repo):
        for m in _STATIC_REF.finditer(page):
            ref = m.group(1)
            if re.match(r'(?:[a-z][a-z0-9+.-]*:|//|#)', ref, re.I) or any(c in ref for c in '{}$?#%') or '..' in ref:
                continue
            url = '/' + ref[2:] if ref.startswith('./') else ref if ref.startswith('/') else '/' + ref
            if url.startswith('/api/') or url == '/' + SW_PATH or not _STATIC_EXT.search(url):
                continue
            if url not in shell and len(shell) < SHELL_MAX:
                shell.append(url)
    return shell


class PwaPlan:
    """What the request decided for this app (name, colours, script), and the icons drawn once per logo/name."""

    def __init__(self, *, prompt: str, colours: dict):
        self.prompt = prompt
        self.theme, self.background, self.on_theme = colours['theme'], colours['background'], colours['on_theme']
        self.colours = dict(colours)
        self.brief_name = brief_name(prompt)
        self._icons: dict[tuple, dict] = {}
        self.last: dict | None = None             # what the last transform wrote, and why not

    def name(self, pages) -> tuple[str | None, str]:
        if self.brief_name:
            return self.brief_name, 'brief'
        title = page_title_name(pages)
        return (title, 'page_title') if title else (None, 'none')

    def icons(self, repo: dict, name: str) -> dict:
        """{'source': 'logo'|'initials', 'files': {path: envelope}} or {'source': ..., 'error': why}."""
        from .repository_assets import AssetCarryError, decode, envelope, is_envelope
        logo = next(((p, c) for p, c in sorted(repo.items())
                     if re.fullmatch(r'assets/148ai-logo\.(?:png|jpg|webp)', p) and is_envelope(c)), None)
        key = ('logo', hashlib.sha256(logo[1].encode()).hexdigest()) if logo else ('initials', initials(name))
        if key not in self._icons:
            try:
                if logo:
                    data = decode(*logo)
                    made = {s: logo_icon(data, s, self.background, self.theme) for s in ICON_SIZES}
                else:
                    made = {s: initials_icon(key[1], s, self.theme, self.on_theme) for s in ICON_SIZES}
                self._icons[key] = {'source': key[0], 'files': {icon_path(s): envelope(made[s], 'image/png')
                                                                for s in ICON_SIZES}}
            except (IconError, AssetCarryError) as exc:
                self._icons[key] = {'source': key[0], 'error': str(exc)[:300],
                                    'code': getattr(exc, 'code', 'PWA_ICON_UNAVAILABLE')}
        return self._icons[key]


def ensure_pwa(repo: dict, plan: PwaPlan) -> dict:
    """The repository with the installable-app files and the page tags. A file the platform writes is always
    rewritten (a repair cannot change or drop it); a page keeps everything it has."""
    out = {p: c for p, c in repo.items() if p not in PLATFORM_FILES}
    pages = pages_of(out)
    name, name_source = plan.name(pages)
    lang, direction, locale_source = page_locale(pages, plan.prompt)
    last = {'name': name, 'name_source': name_source, 'lang': lang, 'dir': direction, 'locale_source': locale_source,
            'theme_color': plan.theme, 'background_color': plan.background, 'colours_source': plan.colours['source'],
            'background_source': plan.colours['background_source'], 'written': [], 'not_written': None}
    plan.last = last
    if not name:
        last['not_written'] = 'PWA_NO_NAME: the brief declares no single business name and no page has a <title>'
        return out
    icons = plan.icons(out, name)
    last['icon_source'] = icons['source']
    if 'error' in icons:
        last['not_written'] = f"{icons['code']}: {icons['error']}"
        return out
    out[MANIFEST_PATH] = json.dumps(manifest(name=name, short=short_name(name), theme=plan.theme,
                                             background=plan.background, lang=lang, direction=direction),
                                    ensure_ascii=False, indent=2) + '\n'
    out.update(icons['files'])
    for path, text in list(out.items()):
        if path in PLATFORM_FILES or not isinstance(text, str) or _TEST_FILE.search(path):
            continue
        if path.lower().endswith(('.html', '.htm')):
            out[path] = _with_tags(text, plan.theme)
        elif path.endswith('.py') and _DOC.search(text):
            new = _DOC.sub(lambda m: _with_tags(m.group(), plan.theme), text)
            if new != text:
                try:
                    compile(new, path, 'exec')
                except SyntaxError:
                    continue                      # the string cannot take the tags: left as written, and said
                out[path] = new
    shell = shell_of(out)
    body = json.dumps(sorted((p, c) for p, c in out.items() if p != SW_PATH), ensure_ascii=False)
    version = hashlib.sha256((json.dumps(shell) + body).encode('utf-8')).hexdigest()[:12]
    out[SW_PATH] = service_worker(shell, version)
    last['written'] = list(PLATFORM_FILES)
    last['shell'] = shell
    return out


class PwaTransform:
    """Runs the transform already installed (logo, images, right-to-left, share tags), then this one; keeps the inner
    one's attributes. What a model reads never holds the platform's own files (they are rewritten after every round)."""

    def __init__(self, inner, plan: PwaPlan):
        self._inner, self.plan = inner, plan

    def __call__(self, repo):
        return ensure_pwa(self._inner(repo) if self._inner is not None else repo, self.plan)

    def redact(self, repo):
        inner = getattr(self._inner, 'redact', None) if self._inner is not None else None
        repo = inner(repo) if callable(inner) else dict(repo)
        return {p: c for p, c in repo.items() if p not in PLATFORM_FILES}

    def redact_text(self, text):
        inner = getattr(self._inner, 'redact_text', None) if self._inner is not None else None
        return inner(text) if callable(inner) else text

    def __getattr__(self, name):
        if name.startswith('__') or self.__dict__.get('_inner') is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


# ------------------------------------------------------------------------------------------------------ static check

_REQUIRED = ('name', 'short_name', 'start_url', 'display', 'theme_color', 'background_color', 'icons')


def manifest_problems(text: str) -> list[str]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        return [f'not JSON ({exc})']
    if not isinstance(data, dict):
        return ['not a JSON object']
    problems = [f'no {k}' for k in _REQUIRED if not data.get(k)]
    if data.get('display') and data['display'] != 'standalone':
        problems.append(f"display is {data['display']!r}, not 'standalone'")
    sizes = {i.get('sizes') for i in data.get('icons') or () if isinstance(i, dict) and i.get('type') == 'image/png'}
    problems += [f'no {s}x{s} PNG icon' for s in ICON_SIZES if f'{s}x{s}' not in sizes]
    return problems


def static_findings(repo: dict, plan: PwaPlan | None) -> list[dict]:
    """What can be read from the files alone (no browser): the platform's files are there and valid, each icon is the
    size it says and not empty, and every page links the manifest and registers the service worker."""
    from .repository_assets import AssetCarryError, decode
    last = (plan.last or {}) if plan is not None else {}
    if last.get('not_written'):
        code, why = last['not_written'].split(': ', 1)
        return [{'code': code, 'why': why}]
    found = []
    text = repo.get(MANIFEST_PATH)
    if not isinstance(text, str):
        found.append({'code': 'PWA_MANIFEST_MISSING', 'why': f'{MANIFEST_PATH} is not in the repository'})
    else:
        problems = manifest_problems(text)
        if problems:
            found.append({'code': 'PWA_MANIFEST_INVALID', 'why': f"{MANIFEST_PATH}: {'; '.join(problems)}"})
    if not isinstance(repo.get(SW_PATH), str) or "addEventListener('fetch'" not in repo.get(SW_PATH, ''):
        found.append({'code': 'PWA_SW_MISSING', 'why': f'{SW_PATH} is not in the repository'})
    for size, path in zip(ICON_SIZES, ICON_PATHS):
        content = repo.get(path)
        if not isinstance(content, str):
            found.append({'code': 'PWA_ICON_MISSING', 'why': f'{path} is not in the repository'})
            continue
        try:
            data = decode(path, content)
        except AssetCarryError as exc:
            found.append({'code': 'PWA_ICON_BAD', 'why': str(exc)[:200]})
            continue
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if img.size != (size, size):
            found.append({'code': 'PWA_ICON_BAD', 'why': f'{path} is {img.size[0]}x{img.size[1]}, not {size}x{size}'})
        why = blank(data)
        if why:
            found.append({'code': 'PWA_ICON_EMPTY', 'why': f'{path} is empty ({why})'})
    unlinked = [(where, lacks) for where, page in pages_of(repo) for lacks in [linked(page)] if lacks]
    if unlinked:
        found.append({'code': 'PWA_PAGE_NOT_LINKED', 'why': '; '.join(f"{w} lacks {', '.join(l)}" for w, l in unlinked[:4])})
    return found


# ------------------------------------------------------------------------------------------------------ the browser

# Runs inside the sandbox's browser profile. Kept free of omni_prod imports. The server is started only after Playwright
# imported, and stopped whatever happens.
PROBE = r'''
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from playwright.sync_api import sync_playwright
c = json.load(open(".omni/project.json"))
port = int(c["port"])
scratch = os.environ.get("OMNI_SCRATCH_DIR") or tempfile.gettempdir()
env = dict(os.environ, PORT=str(port), HOME=scratch, DATA_DIR=scratch, PYTHONDONTWRITEBYTECODE="1")
base = "http://127.0.0.1:%d" % port
out = {"started": False, "manifest": None, "icons": [], "sw": None, "installability": None, "online": None,
       "offline": None, "caches": None, "fetched": {}, "errors": [], "console": [], "shell": {}}
SHELL = json.loads(sys.argv[1]) if len(sys.argv) > 1 else []
SNAP = """() => ({title: document.title, text: ((document.body && document.body.innerText) || '').replace(/\\s+/g, ' ').trim().length,
  h1: ((document.querySelector('h1') || {}).textContent || '').trim().slice(0, 120), url: location.href})"""
SW = """async () => { const reg = await Promise.race([navigator.serviceWorker.ready, new Promise(r => setTimeout(() => r(null), 15000))]);
  const all = await navigator.serviceWorker.getRegistrations();
  return {registrations: all.length, ready: !!reg, scope: reg ? reg.scope : null,
          script: reg && reg.active ? reg.active.scriptURL : null, state: reg && reg.active ? reg.active.state : null,
          controlled: !!navigator.serviceWorker.controller}; }"""
ICON = """async (src) => { try { const r = await fetch(src, {cache: 'no-store'}); const blob = await r.blob();
  const bmp = await createImageBitmap(blob); const cv = document.createElement('canvas'); cv.width = bmp.width; cv.height = bmp.height;
  const x = cv.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, cv.width, cv.height); x.drawImage(bmp, 0, 0);
  const d = x.getImageData(0, 0, cv.width, cv.height).data; let differ = 0;
  for (let i = 0; i < d.length; i += 4) { if (Math.max(Math.abs(d[i] - d[0]), Math.abs(d[i+1] - d[1]), Math.abs(d[i+2] - d[2])) > 24) differ++; }
  return {status: r.status, type: r.headers.get('content-type') || '', width: bmp.width, height: bmp.height, differ: differ, pixels: cv.width * cv.height};
  } catch (e) { return {error: String(e).slice(0, 200)}; } }"""
CACHES = """async () => { const out = []; for (const k of await caches.keys()) { const c = await caches.open(k);
  for (const r of await c.keys()) { const res = await c.match(r); out.push({cache: k, url: r.url, type: res ? (res.headers.get('content-type') || '') : ''}); } }
  return out; }"""
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen(base + c.get("health_path", "/"), timeout=2)
            out["started"] = True
            break
        except Exception:
            time.sleep(0.5)
    for path in ("/manifest.webmanifest", "/sw.js"):
        try:
            with urllib.request.urlopen(base + path, timeout=3) as r:
                out["fetched"][path] = {"status": r.status, "type": r.headers.get("Content-Type", ""), "bytes": len(r.read())}
        except urllib.error.HTTPError as e:
            out["fetched"][path] = {"status": e.code, "type": "", "bytes": 0}
        except Exception as e:
            out["fetched"][path] = {"status": None, "error": str(e)[:200]}
    for path in SHELL[:30]:                                 # what the worker keeps: each must answer, or it never installs
        try:
            with urllib.request.urlopen(base + path, timeout=3) as r:
                out["shell"][path] = r.status
        except urllib.error.HTTPError as e:
            out["shell"][path] = e.code
        except Exception as e:
            out["shell"][path] = str(e)[:80]
    profile = tempfile.mkdtemp(prefix="pwa-profile-", dir=scratch)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(profile, executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                                                   headless=True, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
                                                   viewport={"width": 390, "height": 844}, locale="he-IL")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.on("pageerror", lambda e: out["errors"].append(str(e)[:300]))
        page.on("console", lambda msg: msg.type == "error" and len(out["console"]) < 6 and out["console"].append(msg.text[:300]))
        page.goto(base + "/", wait_until="load", timeout=20000)
        cdp = ctx.new_cdp_session(page)
        am = cdp.send("Page.getAppManifest")
        m = {"url": am.get("url") or "", "errors": [e.get("message", "")[:200] for e in am.get("errors") or []],
             "critical": any(e.get("critical") for e in am.get("errors") or []), "data": None, "parse_error": None}
        if am.get("data"):
            try:
                m["data"] = json.loads(am["data"])
            except ValueError as e:
                m["parse_error"] = str(e)[:200]
        out["manifest"] = m
        data = m["data"] if isinstance(m["data"], dict) else {}
        for icon in (data.get("icons") or [])[:6]:
            if isinstance(icon, dict) and icon.get("src"):
                src = urllib.parse.urljoin(m["url"] or base + "/", icon["src"])
                out["icons"].append({"src": icon["src"], "sizes": icon.get("sizes"), "type": icon.get("type"),
                                     "seen": page.evaluate(ICON, src)})
        sw = page.evaluate(SW)
        if sw.get("ready"):
            # the second visit: every request the page makes as it loads (its data too) now goes through the worker
            page.reload(wait_until="load", timeout=20000)
            page.wait_for_timeout(1500)
            sw = page.evaluate(SW)
        out["sw"] = sw
        out["online"] = page.evaluate(SNAP)
        out["installability"] = [{"id": e.get("errorId"), "arguments": e.get("errorArguments")}
                                 for e in (cdp.send("Page.getInstallabilityErrors").get("installabilityErrors") or [])]
        srv.terminate()                                        # no network: the app's own server is gone too,
        srv.wait(timeout=5)                                    # so nothing can answer but the service worker
        ctx.set_offline(True)
        cold = ctx.new_page()                                  # opened from the home screen, with no network
        off = {"error": None, "status": None, "from_service_worker": None, "snap": None}
        try:
            resp = cold.goto(base + "/", wait_until="load", timeout=15000)
            off["status"] = resp.status if resp else None
            off["from_service_worker"] = bool(resp and resp.from_service_worker)
        except Exception as e:
            off["error"] = str(e).splitlines()[0][:200]
        try:
            off["snap"] = cold.evaluate(SNAP)
        except Exception as e:
            off["error"] = off["error"] or str(e).splitlines()[0][:200]
        out["offline"] = off
        ctx.set_offline(False)
        out["caches"] = page.evaluate(CACHES)
        ctx.close()
finally:
    if srv.poll() is None:
        srv.terminate()
    try:
        srv.wait(timeout=5)
    except Exception:
        srv.kill()
print("OMNI_PWA_PROBE " + json.dumps(out, ensure_ascii=False))
'''


def parse(stdout: str) -> dict | None:
    for line in reversed((stdout or '').splitlines()):
        if line.startswith('OMNI_PWA_PROBE '):
            try:
                found = json.loads(line[len('OMNI_PWA_PROBE '):])
            except ValueError:
                return None
            return found if isinstance(found, dict) else None
    return None


def _icon_findings(m: dict) -> list[dict]:
    out = []
    data = ((m.get('manifest') or {}).get('data')) or {}
    declared = {i.get('sizes'): i for i in (data.get('icons') or ()) if isinstance(i, dict)}
    seen = {i.get('sizes'): i.get('seen') or {} for i in m.get('icons') or ()}
    for s in ICON_SIZES:
        key = f'{s}x{s}'
        if key not in declared:
            continue                                # the manifest finding names it
        got = seen.get(key) or {}
        if got.get('error') or got.get('status') != 200:
            out.append({'code': 'PWA_ICON_NOT_SERVED', 'why': f"icon {declared[key].get('src')} answered "
                                                              f"{got.get('status')} {got.get('error') or ''}".strip()})
        elif (got.get('width'), got.get('height')) != (s, s):
            out.append({'code': 'PWA_ICON_BAD', 'why': f"icon {declared[key].get('src')} decodes at "
                                                       f"{got.get('width')}x{got.get('height')}, not {key}"})
        elif (got.get('differ') or 0) < (got.get('pixels') or 1) / 100:
            out.append({'code': 'PWA_ICON_EMPTY', 'why': f"icon {declared[key].get('src')} shows one colour in the browser"})
    return out


def judge(m: dict) -> list[dict]:
    """Findings of one probe run, each {'code', 'why'}."""
    if not m.get('started'):
        return [{'code': 'PWA_NOT_STARTED', 'why': 'the app did not answer on its health path'}]
    out = []
    fetched = m.get('fetched') or {}
    man = m.get('manifest') or {}
    got = fetched.get('/' + MANIFEST_PATH) or {}
    if not man.get('url'):
        out.append({'code': 'PWA_MANIFEST_MISSING', 'why': 'the page GET / serves links no web app manifest'})
    elif got.get('status') != 200 or man.get('data') is None:
        what = (f"{got.get('status')} {got.get('error') or ''}".strip() if got.get('status') != 200 else
                f"200 with something that is not the manifest (Content-Type {got.get('type')!r})")
        out.append({'code': 'PWA_MANIFEST_NOT_SERVED', 'why': f'GET /{MANIFEST_PATH} answered {what}'})
    else:
        problems = (manifest_problems(json.dumps(man['data'])) if isinstance(man['data'], dict) else ['not a JSON object'])
        problems += [e for e in man.get('errors') or () if man.get('critical')]
        if man.get('parse_error'):
            problems.append(man['parse_error'])
        if problems:
            out.append({'code': 'PWA_MANIFEST_INVALID', 'why': f"the manifest the browser read: {'; '.join(problems)}"})
        out += _icon_findings(m)
    sw = m.get('sw') or {}
    got_sw = fetched.get('/' + SW_PATH) or {}
    if not (sw.get('ready') and sw.get('state') == 'activated'):
        said = [c for c in m.get('console') or () if 'serviceworker' in c.lower().replace(' ', '')][:1]
        missing = [f'{u} answered {s}' for u, s in (m.get('shell') or {}).items() if s != 200][:4]
        out.append({'code': 'PWA_SW_NOT_ACTIVE',
                    'why': (f"no service worker is registered and active (registrations {sw.get('registrations')}, "
                            f"GET /{SW_PATH} answered {got_sw.get('status')} {got_sw.get('type') or ''})"
                            + (f'; the browser said: {said[0]}' if said else '')
                            + (f"; it keeps the page's own files and these did not answer 200: {', '.join(missing)}"
                               if missing else '')).strip()})
    elif not sw.get('controlled'):
        out.append({'code': 'PWA_SW_NOT_ACTIVE', 'why': f"the service worker at {sw.get('script')} does not control the page"})
    errors = m.get('installability')
    if errors is None:
        out.append({'code': 'PWA_NOT_INSTALLABLE', 'why': "Chromium's installability check did not answer"})
    elif errors:
        out.append({'code': 'PWA_NOT_INSTALLABLE', 'why': 'Chromium says it cannot be installed: '
                                                         + ', '.join(str(e.get('id')) for e in errors[:6])})
    online, off = m.get('online') or {}, m.get('offline') or {}
    snap = off.get('snap') or {}
    # the same document: its title, and its main heading (or, with none, at least half of its text)
    offline_ok = (not off.get('error') and off.get('status') == 200 and bool(online.get('text'))
                  and snap.get('title') == online.get('title')
                  and (snap.get('h1') == online.get('h1') if online.get('h1')
                       else (snap.get('text') or 0) * 2 >= online.get('text', 0)))
    if not offline_ok:
        what = off.get('error') or (f"status {off.get('status')}, title {snap.get('title')!r} (online "
                                    f"{online.get('title')!r}), {snap.get('text')} characters of text (online {online.get('text')})")
        out.append({'code': 'PWA_OFFLINE_FAILED', 'why': f'a new tab opened with the network off did not show the home page: {what}'})
    manifest_url = man.get('url') or ''
    stored = [c for c in m.get('caches') or () if '/api/' in (c.get('url') or '')
              or ('json' in (c.get('type') or '').lower() and c.get('url') != manifest_url)]
    if m.get('caches') is None:
        out.append({'code': 'PWA_API_CACHED', 'why': 'the caches could not be read'})
    elif stored:
        out.append({'code': 'PWA_API_CACHED', 'why': 'the caches hold API answers or JSON: '
                                                     + ', '.join(c['url'] for c in stored[:4])})
    return out


_FIX = {
    'PWA_NO_NAME': 'Give the page a <title> with the product name (the brief declares no single business name).',
    'PWA_ICON_UNAVAILABLE': 'The icon could not be drawn on the worker; this is the platform\'s, not the code\'s.',
    'PWA_MANIFEST_MISSING': (f'Keep the <link rel="manifest" href="/{MANIFEST_PATH}"> 148AI adds to the page <head>, and '
                             f'answer GET /{MANIFEST_PATH} with the file {MANIFEST_PATH}.'),
    'PWA_MANIFEST_NOT_SERVED': (f'The server must answer GET /{MANIFEST_PATH} with the bytes of the file {MANIFEST_PATH} '
                                '(Content-Type application/manifest+json). Do not write or change the file.'),
    'PWA_MANIFEST_INVALID': f'Serve {MANIFEST_PATH} exactly as 148AI wrote it; do not write your own manifest.',
    'PWA_SW_MISSING': f'{SW_PATH} is written by 148AI; do not delete it.',
    'PWA_ICON_MISSING': 'The icons under assets/ are written by 148AI; do not delete them.',
    'PWA_ICON_BAD': 'Serve the icon files under assets/ in binary mode with Content-Type image/png.',
    'PWA_ICON_NOT_SERVED': 'Serve every file under assets/ at GET /assets/<name> in binary mode with its Content-Type.',
    'PWA_ICON_EMPTY': 'The icon is empty: the platform draws it from the logo or the initials; report it, do not draw one.',
    'PWA_PAGE_NOT_LINKED': (f'Put in every page <head>: <link rel="manifest" href="/{MANIFEST_PATH}"> and '
                            f"{REGISTER} (in a Python string, use a triple-quoted string so the tags fit)."),
    'PWA_SW_NOT_ACTIVE': (f'The server must answer GET /{SW_PATH} with the bytes of the file {SW_PATH} (Content-Type '
                          'text/javascript; Cache-Control: no-cache), the page must keep the registration script, and '
                          'every file the page loads from this server must answer 200.'),
    'PWA_NOT_INSTALLABLE': 'Serve the manifest, the icons and the service worker as written so the browser can install the app.',
    'PWA_OFFLINE_FAILED': (f'GET / must answer the page itself with status 200 (the service worker keeps it for a start '
                           f'without network); serve {SW_PATH} as written.'),
    'PWA_API_CACHED': f'Do not change {SW_PATH}: it must never store an API answer.',
    'PWA_NOT_STARTED': 'The app must answer HTTP 200 on its health path.',
}
CODES = tuple(_FIX)

RULE = ('Installable app (148AI writes these files after you; do not write, change or delete them): '
        f'{MANIFEST_PATH}, {SW_PATH} and the icons {ICON_PATHS[0]} and {ICON_PATHS[1]}; 148AI also adds the manifest '
        'link and the service-worker registration to every page <head>. The server must answer '
        f'GET /{MANIFEST_PATH} with the bytes of {MANIFEST_PATH} (Content-Type application/manifest+json) and '
        f'GET /{SW_PATH} with the bytes of {SW_PATH} (Content-Type text/javascript; Cache-Control: no-cache); the icons '
        'are served like every file under assets/. GET / answers the page itself with status 200.')


class PwaExecutor:
    """warn: findings are recorded (last, the log, the build evidence) and the build goes on. block: each code found
    fails the round, one acceptance failure per code with what to change."""

    def __init__(self, inner, mode: str, plan: PwaPlan):
        self._inner, self.mode, self.plan, self.last = inner, mode, plan, None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        found = static_findings(repository, self.plan)
        written = dict((self.plan.last or {}))
        if found:
            self.last = {'status': 'fail', 'mode': self.mode, 'stage': 'files', 'findings': found, 'installable': False,
                         'files': written}
        elif not report.passed:
            self.last = {'status': 'NOT_RUN', 'mode': self.mode, 'files': written, 'installable': False,
                         'reason': 'an earlier check of this round failed: the browser check runs on a round that '
                                   'passed them', 'findings': []}
            return report
        else:
            self.last = self._browser(repository, written)
            found = self.last.get('findings') or []
        _LOG.info('PWA mode=%s status=%s findings=%s', self.mode, self.last['status'],
                  [f['code'] for f in found][:12])
        if self.last['status'] == 'NOT_RUN':
            _LOG.warning('GATE_NOT_RUN gate=%s %s', GATE, self.last.get('reason'))
            if self.mode == 'block':
                from .verification_verdict import unverified
                failed = unverified(ACCEPTANCE_ID, self.last.get('reason') or 'not run', report.build_log)
                return replace(report, passed=False, failures=tuple(report.failures) + tuple(failed.failures))
            return report
        if not found or self.mode != 'block':
            return report
        seen, problems = set(), []
        for f in found:
            if f['code'] in seen:
                continue
            seen.add(f['code'])
            problems.append(AcceptanceFailure(ACCEPTANCE_ID, f"{f['code']}: {f['why']}. {_FIX[f['code']]}"))
        return replace(report, passed=False, failures=tuple(report.failures) + tuple(problems))

    def _browser(self, repository, written) -> dict:
        from .preview_runtime import NotPreviewable, parse_preview_contract
        base = {'mode': self.mode, 'files': written, 'installable': False}
        try:
            contract = parse_preview_contract(repository)
        except NotPreviewable as exc:
            return {**base, 'status': 'NOT_RUN', 'reason': f'no preview contract to start the app from: {exc}'[:300],
                    'findings': []}
        run = getattr(self._inner, '_run', None)
        if not contract.runtime.startswith('python') or not callable(run):
            return {**base, 'status': 'NOT_RUN', 'reason': f'no sandbox runtime to start {contract.runtime!r}',
                    'findings': []}
        try:
            shell = json.dumps((self.plan.last or {}).get('shell') or [], separators=(',', ':'))
            staged, argv = staged_script(repository, 'pwa_probe', PROBE, shell)
            result = run(staged, argv, 'pwa-probe', profile='browser')
        except Exception as exc:
            from .verification_verdict import reraise_control
            reraise_control(exc)
            return {**base, 'status': 'NOT_RUN', 'reason': f'the browser check could not start: {type(exc).__name__}: '
                                                           f'{exc}'[:300], 'findings': []}
        measured = parse(str(result.get('stdout', '')))
        if measured is None:
            tail = (str(result.get('stdout', '')) + str(result.get('stderr', '')))[-400:]
            return {**base, 'status': 'NOT_RUN', 'reason': 'the browser check printed no measurement', 'tail': tail,
                    'findings': []}
        found = judge(measured)
        return {**base, 'status': 'fail' if found else 'pass', 'installable': not found, 'findings': found,
                'measured': {k: measured.get(k) for k in ('manifest', 'icons', 'sw', 'installability', 'online',
                                                          'offline', 'fetched', 'shell')},
                'cached': len(measured.get('caches') or ())}


def with_rule(spec):
    """The spec with the serving rule in it, added once. Deterministic, no model."""
    from .product_spec import ProductSpec
    data = spec.to_dict()
    if any(r['id'] == REQUIREMENT for r in data['requirements']):
        return spec
    data['requirements'].append({'id': REQUIREMENT, 'text': RULE, 'kind': 'quality', 'mandatory': False})
    return ProductSpec.from_dict(data)


class PwaArchitect:
    """Wraps the engine's architect: the generator learns to serve the two files before it writes the server (a rule it
    learns only by failing costs a repair round)."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        return with_rule(self._inner.create_spec(prompt, *args, **kwargs))


def colours_of(core, prompt: str) -> dict | None:
    """The app's colours, from the brief. The design contract G-APPLE locked (its primary, background and on-primary
    tokens), else the contract the brief gives; when the brief's palette is not four colours (a customer who named one
    colour: "primary colour #15803d; palette #15803d"), the theme is that primary colour, the text on it the readable of
    black and white, and the background white -- said as the platform's default in the evidence. None when the request
    has no approved Design line at all."""
    from .g_apple import contract as C
    contract = getattr(core, 'design_contract', None)
    if not isinstance(contract, dict):
        try:
            contract = C.build(prompt)
        except C.ContractError:
            contract = None
    if isinstance(contract, dict):
        t = contract['tokens']
        return {'theme': t['--color-primary'], 'background': t['--color-bg'], 'on_theme': t['--color-on-primary'],
                'source': f"design contract {contract.get('fingerprint')}", 'background_source': 'design contract'}
    block = (prompt or '').rsplit('--- Approved project brief', 1)
    line = C._DESIGN.search(block[1]) if len(block) == 2 else None
    primary = re.search(r'primary colour (#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b', line.group('colours')) if line else None
    if not primary:
        return None
    theme = C._hex(C._rgb(primary.group(1)))
    on = '#ffffff' if C.contrast('#ffffff', theme) >= C.contrast('#000000', theme) else '#000000'
    return {'theme': theme, 'background': '#ffffff', 'on_theme': on, 'source': "the brief's primary colour",
            'background_source': 'platform default (the brief states one colour)'}


def decide(prompt: str, colours) -> tuple[bool, str]:
    """(does this build get the installable-app files, why): an app by the route's own test (app_states.applies), with
    colours from an approved brief."""
    from .app_states import applies
    ok, why = applies(prompt)
    if not ok:
        return False, why
    if not isinstance(colours, dict):
        return False, 'no_design_line'
    return True, why


def install(engine, *, prompt: str) -> str:
    """Install the installable-app files and their gate on an app build. Returns the mode, or 'not_applicable'. The
    decision and its reason are kept on the engine for the evidence and said in the log on every build. Installed after
    G-APPLE, which locks the design contract the colours come from."""
    from .skill_units import gate as G
    core = getattr(engine, 'core', engine)
    mode = G.mode(GATE)                                   # an unknown value raises on every build, app or not
    colours = colours_of(core, prompt)
    ok, why = decide(prompt, colours)
    core.pwa_decision = {'applies': ok, 'why': why}
    if not ok:
        _LOG.info('GATE_NOT_APPLICABLE gate=%s reason=%s', GATE, why)
        return 'not_applicable'
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = mode
    core.gate_modes = modes
    if mode == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this app build gets no installable-app files', GATE, GATE)
        return mode
    plan = PwaPlan(prompt=prompt, colours=colours)
    core.pwa_plan = plan
    core.repository_transform = PwaTransform(getattr(core, 'repository_transform', None), plan)
    core.executor = core.pwa_check = PwaExecutor(core.executor, mode, plan)
    carried = False
    for holder in (core, engine):
        architect = getattr(holder, 'architect', None)
        if architect is not None and not isinstance(architect, PwaArchitect):
            holder.architect = PwaArchitect(architect)
        carried = carried or isinstance(getattr(holder, 'architect', None), PwaArchitect)
    core.pwa_rule_carried = carried
    if not carried:
        _LOG.warning('PWA_RULE_NOT_CARRIED: the engine has no architect; the generator is not told to serve the files')
    _LOG.info('GATE_ON gate=%s mode=%s reason=%s name=%s', GATE, mode, why, plan.brief_name or '(page title)')
    return mode


def report(engine) -> dict:
    """For the build evidence ('pwa'): the decision with its reason, the mode, what was written, and the last check."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'pwa_decision', None)
    decision = decision if isinstance(decision, dict) else {}
    modes = getattr(core, 'gate_modes', None)
    checker = getattr(core, 'pwa_check', None)
    plan = getattr(core, 'pwa_plan', None)
    carried = getattr(core, 'pwa_rule_carried', None)
    return {'gate': GATE, 'applies': decision.get('applies'), 'why': decision.get('why'),
            'mode': modes.get(GATE) if isinstance(modes, dict) and decision.get('applies') else None,
            'rule_carried': carried if isinstance(carried, bool) else None,
            'files': plan.last if isinstance(plan, PwaPlan) else None,
            'last': checker.last if isinstance(checker, PwaExecutor) else None}
