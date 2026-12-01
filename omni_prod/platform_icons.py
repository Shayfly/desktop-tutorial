"""A platform icon is the platform's own glyph, placed by the platform and checked in the page (the owner, 2026-11-30).

badge_icons decides WHAT the customer asked for ("אייקון וואטסאפ", "facebook icon": a known platform beside an icon word)
and tells the code generator to make an accessible link button. Telling a model is not a guarantee, so this module makes
the two things that matter deterministic, with no model in either:

  * rewrite() -- a repository transform, run after generation and after every repair (like offscreen and page_locale):
    every <a> of a requested platform (told by its address: wa.me, facebook.com, t.me ...; or by an aria-label that
    names it) gets the platform's official glyph as its first child, in place of any picture or drawing the model put
    there, and an aria-label with the platform's name when it has none. The glyph is the unmodified SVG of the pinned
    simple-icons package vendored in omni_prod/platform_icon_glyphs/ (CC0; sha256 of each file in manifest.json, checked
    on every read), marked data-148ai-icon="<slug>" so a second pass changes nothing;
  * check()   -- the DOM check, an executor wrapper that fails the build round (repairable, with the fix) when a link of
    a requested platform in an HTML page has no aria-label, or no glyph where one is vendored.

What it does NOT do, said not assumed:
  * It never invents an address. A requested platform with no link in any HTML file is `NO_LINK` in the evidence and a
    warning in the log -- the customer gave no address, or the page builds its links in script (not read here).
  * LinkedIn has no glyph: Simple Icons removed it in v14.0.0 because LinkedIn's terms give no permission (the manifest's
    `not_vendored`). Its link gets the aria-label and keeps its text label; the owner decides how to source a glyph.
  * Links created by JavaScript, and links in files that are not HTML pages, are not seen.
  * Whether using a platform's mark as a link icon is within its brand guidelines was not reviewed by a lawyer.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from .autonomous_core import AcceptanceFailure, ExecutionReport

DIR = Path(__file__).with_name('platform_icon_glyphs')
ACCEPTANCE_ID = 'platform-icon'
MARKER_ATTR = 'data-148ai-icon'
PAGE_SUFFIXES = ('.html', '.htm')
_TEST = re.compile(r'(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$')
_ANCHOR = re.compile(r'<a\b([^>]*)>(.*?)</a\s*>', re.I | re.S)
_GLYPH_OR_PICTURE = re.compile(r'<svg\b.*?</svg\s*>|<img\b[^>]*>', re.I | re.S)
_PATH_ONLY = re.compile(r'^<path d="[^"<>]+"/>$')
_LOG = logging.getLogger(__name__)


class GlyphError(ValueError):
    """A vendored glyph is missing or is not the file the manifest recorded. Loud: never a silent skip."""


_MANIFEST: dict | None = None


def manifest() -> dict:
    global _MANIFEST
    if _MANIFEST is None:
        data = json.loads((DIR / 'manifest.json').read_text(encoding='utf-8'))
        for slug, entry in data['icons'].items():
            raw = (DIR / entry['file']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise GlyphError(f'{entry["file"]} is not the file the manifest recorded (sha256 differs)')
        _MANIFEST = data
    return _MANIFEST


def has_glyph(slug: str) -> bool:
    return slug in manifest()['icons']


def glyph(slug: str) -> str:
    """The inline SVG of a platform's glyph: the vendored path, decorative (aria-hidden), in the colour of the text."""
    entry = manifest()['icons'].get(slug)
    if entry is None:
        raise GlyphError(f'no vendored glyph for {slug!r}')
    svg = (DIR / entry['file']).read_text(encoding='utf-8').strip()
    m = re.fullmatch(r'<svg role="img" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><title>[^<]*</title>'
                     r'(<path d="[^"<>]+"/>)</svg>', svg)
    if m is None or not _PATH_ONLY.match(m.group(1)):
        raise GlyphError(f'{entry["file"]} is not a single-path icon this module can place')
    return (f'<svg {MARKER_ATTR}="{slug}" aria-hidden="true" focusable="false" width="24" height="24" '
            f'viewBox="0 0 24 24" fill="currentColor" xmlns="http://www.w3.org/2000/svg">{m.group(1)}</svg>')


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'(?<![\w-]){re.escape(name)}\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', attrs, re.I)
    return None if m is None else (m.group(1) if m.group(1) is not None else m.group(2))


_SCHEMES = {'whatsapp:': 'whatsapp', 'tg:': 'telegram', 'waze:': 'waze'}


def _host_match(href: str, hosts: list[str]) -> bool:
    href = (href or '').strip()
    if not re.match(r'(?:https?:)?//', href, re.I):
        return False
    parts = urlsplit(href)
    host = (parts.hostname or '').lower()
    where = host + parts.path.lower()
    for h in hosts:
        if '/' in h:
            if where.startswith(h) or where.startswith('www.' + h):
                return True
        elif host == h or host.endswith('.' + h):
            return True
    return False


def platform_of(attrs: str, wanted: dict[str, str]) -> str | None:
    """The slug of the requested platform this <a> is the link to, by its address or by the name in its aria-label or
    title. `wanted` maps slug -> name."""
    hosts = manifest()['hosts']
    href = (_attr(attrs, 'href') or '').strip()
    scheme = next((slug for prefix, slug in _SCHEMES.items() if href.lower().startswith(prefix)), None)
    for slug in wanted:
        if slug == scheme or _host_match(href, hosts.get(slug, [])):
            return slug
    for key in ('aria-label', 'title'):
        label = (_attr(attrs, key) or '').strip().casefold()
        for slug, name in wanted.items():
            if label and label == name.casefold():
                return slug
    return None


def _line(text: str, pos: int) -> int:
    return text.count('\n', 0, pos) + 1


def _rewrite_text(path: str, text: str, wanted: dict[str, str]) -> tuple[str, list[str]]:
    done: list[str] = []

    def fix(m: re.Match) -> str:
        attrs, inner = m.group(1), m.group(2)
        slug = platform_of(attrs, wanted)
        if slug is None:
            return m.group(0)
        changes = []
        if not (_attr(attrs, 'aria-label') or '').strip():
            attrs = re.sub(r'(?<![\w-])aria-label\s*=\s*(?:"[^"]*"|\'[^\']*\')', '', attrs, flags=re.I).rstrip()
            attrs = f'{attrs} aria-label="{wanted[slug]}"'
            changes.append('aria-label')
        if has_glyph(slug) and f'{MARKER_ATTR}="{slug}"' not in inner:
            inner = glyph(slug) + _GLYPH_OR_PICTURE.sub('', inner, count=1)
            changes.append('glyph')
        if changes:
            done.append(f'{path}:{_line(text, m.start())} {slug} {"+".join(changes)}')
            return f'<a{attrs}>{inner}</a>'
        return m.group(0)

    return _ANCHOR.sub(fix, text), done


def rewrite(repo: dict, platforms: list[dict]) -> tuple[dict, list[str]]:
    """(repository, ['path:line slug what', ...] changed). Only HTML pages, only links of the requested platforms."""
    wanted = {p['platform']: p['name'] for p in platforms}
    out, done = dict(repo), []
    for path, text in repo.items():
        if not isinstance(text, str) or _TEST.search(path) or not path.lower().endswith(PAGE_SUFFIXES):
            continue
        new, changed = _rewrite_text(path, text, wanted)
        if changed:
            out[path] = new
            done.extend(changed)
    return out, done


def check(repo: dict, platforms: list[dict]) -> tuple[list[dict], list[str]]:
    """(one evidence row per requested platform, the problems). A link of a requested platform needs a non-empty
    aria-label and, where a glyph is vendored, the glyph. No link at all is NO_LINK, not a problem (nothing is invented)."""
    wanted = {p['platform']: p['name'] for p in platforms}
    seen: dict[str, list[tuple[str, int, bool, bool]]] = {slug: [] for slug in wanted}
    for path, text in sorted(repo.items()):
        if not isinstance(text, str) or _TEST.search(path) or not path.lower().endswith(PAGE_SUFFIXES):
            continue
        for m in _ANCHOR.finditer(text):
            slug = platform_of(m.group(1), wanted)
            if slug is not None:
                seen[slug].append((path, _line(text, m.start()), bool((_attr(m.group(1), 'aria-label') or '').strip()),
                                   f'{MARKER_ATTR}="{slug}"' in m.group(2) and '<path' in m.group(2)))
    rows, problems = [], []
    for slug, name in wanted.items():
        links = seen[slug]
        vendored = has_glyph(slug)
        bad = [(p, n, label, g) for p, n, label, g in links if not label or (vendored and not g)]
        status = 'NO_LINK' if not links else ('FAILED' if bad else 'OK')
        rows.append({'platform': slug, 'name': name, 'status': status, 'links': len(links),
                     'glyph': (f'simple-icons {manifest()["package"]["version"]} sha256 '
                               f'{manifest()["icons"][slug]["sha256"][:12]}') if vendored else 'not_vendored',
                     **({'reason': 'the page has no link to this platform'} if status == 'NO_LINK' else {})})
        for p, n, label, g in bad:
            problems.append(f'the {name} link at {p}:{n} has ' + ' and '.join(
                x for x in (None if label else 'no aria-label', None if (g or not vendored) else 'no platform glyph') if x))
    return rows, problems


class PlatformIcons:
    """The repository transform and the DOM-check executor of one build's platform icons."""

    def __init__(self, platforms: list[dict]):
        self.platforms = list(platforms)
        self.rewritten: list[str] = []
        self.rows: list[dict] = []


class _Chained:
    def __init__(self, inner, state: PlatformIcons):
        self._inner, self._state = inner, state

    def __call__(self, repo):
        repo, done = rewrite(self._inner(repo) if self._inner is not None else repo, self._state.platforms)
        if done:                                   # a platform edit of generated code is said, never silent
            _LOG.info('PLATFORM_ICON_PLACED %s', '; '.join(done)[:600])
        self._state.rewritten.extend(done)
        return repo

    def __getattr__(self, name):
        if name.startswith('__') or self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


class PlatformIconsExecutor:
    def __init__(self, inner, state: PlatformIcons):
        self._inner, self._state = inner, state

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        rows, problems = check(repository, self._state.platforms)
        self._state.rows[:] = rows
        for row in rows:
            if row['status'] == 'NO_LINK':
                _LOG.warning('PLATFORM_ICON_NO_LINK platform=%s: the page has no link to it', row['platform'])
        if not problems:
            return report
        fails = [AcceptanceFailure(ACCEPTANCE_ID, (
            f'Platform icon: {text}. Make it <a href="the address the customer gave" aria-label="<platform name>">; the '
            f'platform places the official glyph inside it. Do not draw or generate the icon.')) for text in problems]
        return ExecutionReport(False, tuple(report.failures) + tuple(fails), report.build_log)


def install(engine, platforms: list[dict]) -> PlatformIcons | None:
    """Chain the placement onto the engine's repository transform and the DOM check onto its executor. None when the
    customer asked for no platform icon. The state is kept on the engine (`platform_icon_links`, `platform_icon_placed`)
    for the build's evidence."""
    if not platforms:
        return None
    manifest()                                      # a vendored file that differs from its sha256 stops the build here
    core = getattr(engine, 'core', engine)
    state = PlatformIcons(platforms)
    core.repository_transform = _Chained(getattr(core, 'repository_transform', None), state)
    core.executor = PlatformIconsExecutor(core.executor, state)
    core.platform_icon_links, core.platform_icon_placed = state.rows, state.rewritten
    return state
