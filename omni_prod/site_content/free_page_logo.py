"""The customer's own logo on a free page (route reason owner_full_page): told once, shown, seen, and its favicons in the head.

Root cause (the audit of 2027-01-01): a logo the customer chose (logo_picker, two SVG files: for a light and for a dark ground) or uploaded
(uploaded_assets) was ordered into the header by the brief's line, forbidden by the page rules ("only a logo file listed among the
pictures", and it was never listed) and by SITE-ASSETS ("use no other picture"). Nothing checked that it was seen, and the kit's favicons reached no page.

With no logo nothing here speaks: the owner's rule stays, the business name in type and no drawn symbol.
"""
from __future__ import annotations

import json
import logging
import re

from ..browser_probe import BROWSER_PROFILE
from ..sandbox_script import staged_script

_LOG = logging.getLogger(__name__)
VIEWPORTS = {'mobile': (390, 844), 'desktop': (1280, 800)}
MARK = 'OMNI_FREE_PAGE_LOGO '
MIN_WIDTH, MIN_HEIGHT = 24, 16          # smaller than this nobody reads a mark
MIN_CONTRAST, MIN_DIFFERENCE = 1.5, 64  # a mark under BOTH cannot be told from its ground (a lenient floor, not WCAG)


def logos_of(core, prompt: str) -> list[dict]:
    """The logo files this build carries: [{id, marker, file, ground}]; `file` is a prefix for an upload (its type is its own).
    [] when the customer has none."""
    from .. import logo_picker as LP
    from .. import uploaded_assets as UA
    if getattr(core, 'logo_kit_files', None):
        return [{'id': ident, 'marker': LP.marker(name), 'file': LP.SITE_FILES[name][1], 'ground': ground}
                for ident, name, ground in (('brand-logo', 'logo', 'light'), ('brand-logo-dark', 'logo-dark', 'dark'))]
    if UA._BINDING.search(prompt or ''):
        return [{'id': 'brand-logo', 'marker': UA.MARKER, 'file': 'assets/148ai-logo.', 'ground': None}]
    return []


def rule(logos: list[dict], name: str) -> str:
    """The brand line of the page rules when the customer has a logo."""
    listed = ' | '.join(f'<img data-148-asset="{x["id"]}" src="{x["marker"]}" alt="{name or "the business name"}">'
                        + (f' for a {x["ground"]} ground' if x['ground'] else '') for x in logos)
    return ('The brand is the customer\'s own logo. It is one of the site\'s pictures, given by the platform, so the rule about SVG files does '
            f'not speak of it: {listed}. Show it on the first screen, in the header when the page has one, linked to the home page or its top, '
            'on a phone and on a wide screen, 32 to 72 px high with its own proportions (width: auto). '
            + ('Use the file made for the ground it stands on; over a picture give it a calm ground. ' if len(logos) > 1 else
               'Give it a ground it is clearly seen on: its colours cannot be changed. ')
            + 'Never redraw, recolour, crop, stretch or filter it, and draw no second mark beside it. Where the logo itself '
            'says the name, do not set the name in type right beside it; the name still stands in text in the footer. The browser tab icons are added by the platform.')


def _is(src: str, logo: dict) -> bool:
    return src == logo['marker'] or src.split('?')[0].lstrip('./').startswith(logo['file'])


def missing(images: list[str], logos: list[dict]) -> list[str]:
    """`images`: the src of every <img> of the page."""
    if not logos or any(_is(src, logo) for src in images for logo in logos):
        return []
    return [f'the customer\'s own logo is not on the page: show <img data-148-asset="{logos[0]["id"]}" src="{logos[0]["marker"]}"> on the first screen']


_HEAD_END = re.compile(r'</head\s*>', re.I)


def with_icons(html: str, core) -> str:
    """The kit's favicons and the apple-touch icon in the head of a page that declares none. og:image is not touched here."""
    from .. import logo_picker as LP
    from ..site_art import present
    if not getattr(core, 'logo_kit_files', None):
        return html
    has = present(html)
    file = {name: path for name, (_, path) in LP.SITE_FILES.items()}
    tags = '' if 'icon' in has else (
        f'<link rel="icon" href="{file["favicon"]}" type="image/svg+xml">'
        f'<link rel="icon" href="{file["favicon-32"]}" type="image/png" sizes="32x32">'
        f'<link rel="icon" href="{file["favicon-16"]}" type="image/png" sizes="16x16">')
    tags += '' if 'apple-touch-icon' in has else f'<link rel="apple-touch-icon" href="{file["apple-touch"]}" sizes="180x180">'
    return _HEAD_END.sub(lambda m: tags + m.group(0), html, count=1) if tags else html


# Runs inside the sandbox; argv[1] = 'mobile' or 'desktop'. Free of omni_prod imports. The page is opened as a visitor sees it first:
# every logo picture on the first screen is photographed, hidden, and photographed again. What changed is the mark on its real ground.
CHANGED_JS = r"""async ([one, two]) => {
  const read = async (png) => { const i = new Image(); i.src = 'data:image/png;base64,' + png; await i.decode();
    const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const g = c.getContext('2d'); g.drawImage(i, 0, 0);
    return g.getImageData(0, 0, c.width, c.height).data; };
  const a = await read(one), b = await read(two), ratios = [], steps = [];
  const lum = (p, i) => [p[i], p[i + 1], p[i + 2]].map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((s, v, k) => s + v * [0.2126, 0.7152, 0.0722][k], 0);
  for (let i = 0; i < Math.min(a.length, b.length); i += 4) {
    const step = Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]), Math.abs(a[i + 2] - b[i + 2]));
    if (step < 6) continue;
    const x = lum(a, i), y = lum(b, i); steps.push(step); ratios.push((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)); }
  const top = (l) => l.sort((x, y) => x - y)[Math.floor(l.length * 0.9)] || 0;
  return {changed: steps.length, contrast: top(ratios) || 1, step: top(steps)}; }"""
SCRIPT = r'''
import base64, json, os, subprocess, sys, time, urllib.request
VIEW = %(views)r[sys.argv[1]]
FILES = %(files)s
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%%d/" %% port
for _ in range(60):
    try:
        urllib.request.urlopen(base, timeout=2); break
    except Exception:
        time.sleep(0.5)
FIND = """(files) => [...document.images].map((e, i) => { const r = e.getBoundingClientRect();
  const left = Math.max(r.left, 0), top = Math.max(r.top, 0), right = Math.min(r.right, innerWidth), bottom = Math.min(r.bottom, innerHeight);
  return {i, ours: files.some(f => new URL(e.src, location.href).pathname.startsWith('/' + f)), loaded: e.naturalWidth > 0,
    shown: e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}), x: left, y: top, width: right - left, height: bottom - top,
    whole: r.width <= right - left + 1 && r.height <= bottom - top + 1}; }).filter(e => e.ours)"""
from playwright.sync_api import sync_playwright
seen = []
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    page = browser.new_page(viewport={"width": VIEW[0], "height": VIEW[1]}, reduced_motion="reduce")
    page.set_default_timeout(4000)
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    page.goto(base, wait_until="load", timeout=15000)
    page.wait_for_timeout(1500)
    for box in page.evaluate(FIND, FILES)[:6]:
        if box["loaded"] and box["shown"] and box["width"] >= 1 and box["height"] >= 1:
            clip = {k: box[k] for k in ("x", "y", "width", "height")}
            one = base64.b64encode(page.screenshot(clip=clip)).decode()
            page.evaluate("i => { document.images[i].style.setProperty('visibility', 'hidden', 'important'); }", box["i"])
            two = base64.b64encode(page.screenshot(clip=clip)).decode()
            page.evaluate("i => { document.images[i].style.removeProperty('visibility'); }", box["i"])
            blank = browser.new_page()
            box.update(blank.evaluate(%(changed)r, [one, two]))
            blank.close()
        seen.append(box)
    browser.close()
srv.terminate()
print(%(mark)r + json.dumps(seen), flush=True)
'''


def script_for(logos: list[dict]) -> str:
    return SCRIPT % {'views': VIEWPORTS, 'files': json.dumps([x['file'] for x in logos]), 'changed': CHANGED_JS, 'mark': MARK}


def judged(seen: list[dict], width: int) -> list[str]:
    """What is wrong with the logo on the first screen of this width; [] when one of its pictures is clearly seen."""
    why = 'it is not on the first screen'
    for box in seen:
        if not box.get('loaded'):
            why = 'its file does not load'
        elif not box.get('shown') or box['width'] < 1 or box['height'] < 1:
            continue
        elif not box.get('whole'):
            why = 'the edge of the screen cuts it'
        elif box['width'] < MIN_WIDTH or box['height'] < MIN_HEIGHT:
            why = f'it is {round(box["width"])} by {round(box["height"])} px, too small to read'
        elif not box.get('changed'):
            why = 'something covers it, or it has the colour of its ground'
        elif box['contrast'] < MIN_CONTRAST and box['step'] < MIN_DIFFERENCE:
            why = (f'it is almost the colour of its ground (contrast {box["contrast"]:.2f}:1): put it on a ground it is clearly seen on, or use its '
                   'other file')
        else:
            return []
    return [f'at {width}px: the customer\'s own logo cannot be seen: {why}']


def tried(repository: dict, logos: list[dict], run, record: dict, *, passed: bool) -> list[str]:
    """The logo looked at in a real browser on both widths. A page that passed everything else and could not be looked at is a
    finding, never a silent pass; without a sandbox the chain itself says it verified nothing."""
    if not callable(run):
        record['logo'] = {'status': 'NOT_RUN', 'reason': 'no sandbox runner'}
        return []
    from ..verification_verdict import reraise_control
    findings, why = [], ''
    for viewport, (width, _) in VIEWPORTS.items():
        try:
            staged, argv = staged_script(repository, 'free_page_logo', script_for(logos), viewport)
            out = str(run(staged, argv, f'free-page-logo-{viewport}', profile=BROWSER_PROFILE).get('stdout', ''))
            line = next(x for x in reversed(out.splitlines()) if x.startswith(MARK))
            findings += judged(json.loads(line[len(MARK):]), width)
        except Exception as exc:          # the sandbox or the script, not the page
            reraise_control(exc)          # a cancel, a deadline or a budget stop ends the build
            why = f'{type(exc).__name__}: {str(exc)[:160]}'
            _LOG.warning('FREE_PAGE_LOGO_NOT_RUN %s %s', viewport, why)
    record['logo'] = {'status': 'NOT_RUN', 'reason': why} if why else {'status': 'RUN', 'findings': len(findings)}
    if why and passed:
        findings.append(f'the customer\'s own logo could not be looked at in a browser ({why})')
    return findings
