"""Google draws the site's own visuals on the OWNER's account (owner orders 2026-12-20: "גוגל יצייר את הכול" and, for now, everything runs on
his account only). Behind OMNI_SITE_ART=owner and pricing.owner_account, as game_studio_art.art_enabled is; every other account builds exactly as
on main (nothing here runs for it, tests/test_site_art.py::TestOtherAccountsAreMain).

What is asked, at most MAX_SITE_IMAGES pictures per build, each through the platform's one image seam (providers.image_provider.build_image_provider:
Google today, with its durable submission journal, the idempotency key `<build>:site-art:<role>` so a repair or a resumed build pays nothing again,
the spend kill switch model_policy.external_spend_enabled, and the unknown-price rule):

  hero    a site whose page has no main picture (no generated hero, no photo of the customer's, no Unsplash pick, the customer did not say "no
          pictures"). Bound like any generated image (generated_images.add_generated: marker, file under assets/, prompt block), so the section
          library shows it in place of its line-art panel (section_library.ARTS) and the code model is given it instead of drawing an SVG hero.
  symbol  a site with no logo kit and no uploaded logo: a simple brand mark, from which brand_logo.kit.from_upload makes the favicons, the
          apple-touch icon and the app icons (the kit's own code, no second icon maker).
  share   the 1200x630 link-preview picture: a generated scene of the business, with the REAL logo (the kit's lockup, or the symbol above)
          composited on top in code, so no letter is drawn by the model.

Kept in code, never asked: the wordmark text, badges, channel glyphs and trademarks, UI icons, the 148AI badge and the team initials. The app
icon tile (brand_logo.kit._pick_tile) stays a solid colour: it is chosen for the symbol's contrast, and a picture behind a 32 px symbol has
no single colour to measure that contrast against.

A build never fails because of art: a provider that is not configured, a closed kill switch, a refused quote, a failed call or a picture that
does not pass game_kit.art.check_image leaves today's code-drawn result, and the report (`core.site_art`, the build evidence `site_art`) names
each fallback and its reason.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

from .image_prompt import IMAGE_CAPABILITY, NEGATIVE, english_for

_LOG = logging.getLogger(__name__)
SITE_ART_MODES = ('off', 'owner')
ROLES = ('hero', 'symbol', 'share')
# The cap of this module, per build (named in the PR): one of each role. A site on main asks today, per build, one default hero on a content site
# (media_pipeline.DEFAULT_HERO_PROMPT), an icon only when a logo is asked, and the gallery or the items when the customer names them (all under
# capability_planner.MAX_IMAGES_PER_BUILD = 50), plus three logo sketches in the chat (brand_logo SketchCap). This module adds at most 3.
MAX_SITE_IMAGES = 3
# Spend caps on the provider's own quote, checked BEFORE each request (fail closed: an unpriced quote is refused). The owner's account is exempt
# from the 2 USD build cap and keeps only the runaway bound (pricing.FOUNDER_SAFETY_*), so these are this module's own: 0.20 a picture, 0.50 a build
# (three pictures at the configured Google price, 0.15, are 0.45; above 0.1667 a picture the third one is refused and the report says so).
MAX_IMAGE_USD, MAX_BUILD_USD = Decimal('0.20'), Decimal('0.50')
MAX_IMAGE_BYTES = 300_000          # game_kit.schema.ART_MAX_BYTES: the bound check_image holds every picture to
OG_SIZE = (1200, 630)
ICON_SIZES = (16, 32, 48)
ART_DIR = 'assets/site-art'
OG_PATH = f'{ART_DIR}/og-image.jpg'
KIT_OG = 'assets/brand/og-image.png'
HERO_PURPOSE = 'hero/brand visual'
HERO_REQUIREMENT = 'site-art-hero'
FALLBACK = {
    'hero': "today's hero: the section library's line-art panel, or the code model's own hero",
    'symbol': 'no favicon, apple-touch icon or app icon (as on main)',
    'share': "the logo kit's share image (the logo on a flat colour), or no share image without a kit (as on main)",
}
_NO_PICTURES = re.compile(r'(?:בלי|ללא|אין)\s+(?:אף\s+)?(?:תמונות|תמונה|צילומים)|no (?:images|pictures|photos)|without (?:images|pictures|photos)', re.I)
_SITE_WORDS = re.compile(r'אתר|דף נחיתה|עמוד נחיתה|website|landing page|web site|homepage', re.I)
_CONTENT_SITE = 'Product kind: CONTENT-ONLY website'


class SiteArtError(RuntimeError):
    """One picture could not be made or used; the caller records it and keeps the code-drawn result."""


def site_art_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get('OMNI_SITE_ART') or 'off').strip().lower()
    if raw not in SITE_ART_MODES:
        raise ValueError(f'OMNI_SITE_ART must be one of {list(SITE_ART_MODES)}, not {raw!r}')
    return raw


def site_art_enabled(account_id, env=None) -> bool:
    """May THIS account's site get generated visuals? Only the owner's own account (pricing.owner_account, hard-coded), and only with the flag on."""
    if site_art_mode(env) == 'off':
        return False
    from .pricing import owner_account
    return owner_account(account_id)


def customer_words(prompt: str) -> str:
    return (prompt or '').split('--- Approved project brief')[0]


def is_site(prompt: str) -> bool:
    """A website or a landing page (the LANDING_CONVERSION skill's scope): the brief's content-site line, or the customer's own words."""
    return _CONTENT_SITE in (prompt or '') or bool(_SITE_WORDS.search(customer_words(prompt)))


def subject_of(prompt: str) -> str:
    """What the pictures show: the approved brief's business (capability_planner, the default hero's own source), else the customer's words."""
    from .capability_planner import _brief_business_line, business_subject
    return business_subject(prompt) or _brief_business_line(prompt) or customer_words(prompt).strip()[:600]


def hero_prompt(english: str) -> str:
    return (f'A premium, original hero image for the website of this business: {english.rstrip(".")}. A wide, calm photographic composition '
            'of the business at its best, natural light, room on one side for a headline, no people\'s faces, no copyrighted logos or characters. '
            + NEGATIVE)


def symbol_prompt(english: str) -> str:
    return (f'A simple, bold brand symbol for this business: {english.rstrip(".")}. One centred emblem, flat colours (two or three), clean '
            'geometric shapes that stay readable at 16 pixels, generous empty margin, on a plain flat white background. ' + NEGATIVE)


def share_prompt(english: str) -> str:
    return (f'A wide, atmospheric brand scene for a link preview of this business: {english.rstrip(".")}. Soft depth of field, the centre '
            'calm and uncluttered (a logo is placed there later), no people\'s faces. ' + NEGATIVE)


def ask(provider, *, build_id: str, role: str, purpose: str, prompt: str, ratio: str, spend: dict, note: dict) -> tuple[bytes, str]:
    """One picture through the provider seam: the count cap and the spend caps first, then submit with `<build>:site-art:<role>`, poll, collect."""
    from .capabilities import CapabilityRequirement
    from .provider_contracts import unpriced
    if role not in ROLES:
        raise ValueError(f'unknown site art role {role!r}; one of {ROLES}')
    if spend['calls'] >= MAX_SITE_IMAGES:
        raise SiteArtError(f'{role} refused before any request: {spend["calls"]} of {MAX_SITE_IMAGES} site pictures of this build are used')
    req = CapabilityRequirement(id=f'site-art-{role}', key=IMAGE_CAPABILITY, purpose=purpose, required=False,
                                constraints={'prompt': prompt, 'aspect_ratio': ratio})
    quote = provider.quote(req)
    if unpriced(quote.pricing_version):
        note['quote'] = 'unknown'
        raise SiteArtError(f'{role} refused before any request: the provider quote carries no price (no spend without a number)')
    try:
        price = Decimal(str(quote.maximum_cost_usd))
    except ArithmeticError as exc:
        note['quote'] = 'unreadable'
        raise SiteArtError(f'{role} refused before any request: the quote {str(quote.maximum_cost_usd)[:40]!r} is not a number') from exc
    if not price.is_finite() or price < 0:
        note['quote'] = 'unreadable'
        raise SiteArtError(f'{role} refused before any request: the quote {price} is not a finite number of at least 0')
    note['quote'] = str(price)
    if price > MAX_IMAGE_USD:
        raise SiteArtError(f'{role} refused before any request: its quote {price} USD is over the {MAX_IMAGE_USD} USD cap of one picture')
    if spend['quoted'] + price > MAX_BUILD_USD:
        raise SiteArtError(f'{role} refused before any request: {spend["quoted"]} USD quoted so far plus {price} is over the '
                           f'{MAX_BUILD_USD} USD cap of the site pictures of one build')
    spend['quoted'] += price
    spend['calls'] += 1
    handle = provider.submit(req, idempotency_key=f'{build_id}:site-art:{role}')
    state = provider.poll(handle)
    if state.status != 'SUCCEEDED':
        raise SiteArtError(f'the image provider ended {role} as {state.status}')
    result = provider.collect(handle)
    if not result.payloads or not result.payloads[0].data:
        raise SiteArtError(f'the image provider returned no picture for {role}')
    p = result.payloads[0]
    return bytes(p.data), p.mime_type


def checked(data: bytes, mime: str, *, role: str, place: str) -> tuple[bytes, str, int, int]:
    """The picture as the page carries it: re-encoded without metadata within MAX_IMAGE_BYTES (web_rendition), then game_kit.art.check_image."""
    from .game_kit.art import check_image
    from .web_rendition import RenditionError, rendition
    if mime not in ('image/png', 'image/jpeg', 'image/webp'):
        raise SiteArtError(f'{role}: a picture of type {mime!r} cannot be carried')
    try:
        r = rendition(data, mime, place=place, max_bytes=MAX_IMAGE_BYTES, label=f'site-art-{role}')
    except (RenditionError, ValueError, OSError) as exc:
        raise SiteArtError(f'{role} is not an image that can be used: {type(exc).__name__}') from exc
    if r.get('over_budget'):
        raise SiteArtError(f'{role} is {r["bytes"]} bytes after fitting; at most {MAX_IMAGE_BYTES}')
    why = check_image('background', r['data'], r['mime'])
    if why:
        raise SiteArtError(f'{role} failed check_image: {why}')
    return r['data'], r['mime'], r['width'], r['height']


def _open(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def share_image(scene: bytes, mark=None, panel: str = '#ffffff') -> bytes:
    """The 1200x630 share picture: the scene cropped to cover, and the real mark (an RGBA image: the kit's lockup or the symbol) on a soft panel
    in the centre. JPEG: a photographic scene as a PNG would be several times the weight."""
    from PIL import Image, ImageDraw
    w, h = OG_SIZE
    im = _open(scene).convert('RGB')
    k = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * k)), max(h, round(im.height * k))), Image.LANCZOS)
    left, top = (im.width - w) // 2, (im.height - h) // 2
    canvas = im.crop((left, top, left + w, top + h))
    if mark is not None:
        mark = mark.convert('RGBA')
        k = min(w * 0.5 / mark.width, h * 0.4 / mark.height)
        mark = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
        pad = 36
        box = ((w - mark.width) // 2 - pad, (h - mark.height) // 2 - pad, (w + mark.width) // 2 + pad, (h + mark.height) // 2 + pad)
        rgb = tuple(int(panel[i:i + 2], 16) for i in (1, 3, 5))
        layer = Image.new('RGBA', OG_SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle(box, radius=28, fill=rgb + (235,))
        layer.paste(mark, ((w - mark.width) // 2, (h - mark.height) // 2), mark)
        canvas = Image.alpha_composite(canvas.convert('RGBA'), layer).convert('RGB')
    out = io.BytesIO()
    canvas.save(out, 'JPEG', quality=85, optimize=True, progressive=True)
    return out.getvalue()


def icons_from_symbol(symbol: bytes) -> dict:
    """The favicons, apple-touch and app icons, made by the logo kit's own code (brand_logo.kit.from_upload) from the generated symbol."""
    from .brand_logo import kit
    k = kit.from_upload(data=symbol, mime='image/png', sha256=hashlib.sha256(symbol).hexdigest())
    names = {f'brand/favicon-{n}.png': f'{ART_DIR}/favicon-{n}.png' for n in ICON_SIZES}
    names.update({'brand/icon-180.png': f'{ART_DIR}/apple-touch-icon.png', 'brand/icon-192.png': f'{ART_DIR}/icon-192.png',
                  'brand/icon-512.png': f'{ART_DIR}/icon-512.png'})
    return {site: k.files[name] for name, site in names.items()}


def head_links(files: dict) -> dict:
    """{kind: tag} for the head of a page that has none of them; only for the files that exist."""
    out = {}
    if f'{ART_DIR}/favicon-32.png' in files:
        out['icon'] = ''.join(f'<link rel="icon" href="{ART_DIR}/favicon-{n}.png" type="image/png" sizes="{n}x{n}">' for n in (32, 16))
        out['apple-touch-icon'] = f'<link rel="apple-touch-icon" href="{ART_DIR}/apple-touch-icon.png" sizes="180x180">'
    if OG_PATH in files:
        out['og:image'] = f'<meta property="og:image" content="{OG_PATH}">'
    return out


_HEAD_END = re.compile(r'</head\s*>', re.I)
_TEST_FILE = re.compile(r'(?:^|/)(?:tests?/|test_[^/]*\.py$)|\.test\.[a-z]+$', re.I)
_ICON_LINK = re.compile(r'<link\b[^>]*\brel\s*=\s*["\'](?:shortcut\s+)?icon["\']', re.I)
_APPLE_LINK = re.compile(r'<link\b[^>]*\brel\s*=\s*["\']apple-touch-icon', re.I)
_OG_IMAGE = re.compile(r'<meta\b[^>]*\bproperty\s*=\s*["\']og:image["\']', re.I)
_PRESENT = {'icon': _ICON_LINK, 'apple-touch-icon': _APPLE_LINK, 'og:image': _OG_IMAGE}


def place_files(repo: dict, files: dict, links: dict, *, kit_og: bool) -> dict:
    """The repository with the art files, each served page given the head tags it lacks, and (with a kit) the kit's og:image pointed at the scene."""
    from .repository_assets import envelope
    out = dict(repo)
    for path, text in repo.items():
        if not isinstance(text, str) or _TEST_FILE.search(path) or not path.lower().endswith(('.html', '.htm')):
            continue
        new = text
        if kit_og and OG_PATH in files:
            new = new.replace(f'content="{KIT_OG}"', f'content="{OG_PATH}"')
        add = ''.join(tag for kind, tag in links.items() if not _PRESENT[kind].search(new))
        m = _HEAD_END.search(new)
        if add and m:
            new = new[:m.start()] + add + new[m.start():]
        out[path] = new
    for path, (data, mime) in files.items():
        out[path] = envelope(data, mime)
    return out


class SiteArtTransform:
    """After generation and after every repair: the art files and the head tags (the same shape as logo_picker.KitTransform)."""

    def __init__(self, inner, files: dict, *, kit_og: bool):
        self._inner, self.files, self.kit_og = inner, dict(files), kit_og
        self.links = head_links(self.files)

    def __call__(self, repo):
        repo = self._inner(repo) if self._inner is not None else repo
        return place_files(repo, self.files, self.links, kit_og=self.kit_og)

    def redact(self, repo):
        out = {p: t for p, t in repo.items() if p not in self.files}
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


@dataclass
class Needs:
    """What this site lacks today, decided before anything is asked."""
    hero: bool
    symbol: bool
    share: bool
    lockup: object = None              # the kit's light lockup as RGBA (PIL), when the site carries a kit
    panel: str = '#ffffff'             # the panel colour behind the mark: the kit's light background
    skipped: list = field(default_factory=list)


def needs_for(core, *, prompt: str) -> Needs:
    from .generated_images import _kind
    skipped = []
    generated = list(getattr(core, 'generated_images', None) or ())
    uploaded = list(getattr(core, 'uploaded_images', None) or ())
    has_hero = any(_kind(getattr(i, 'purpose', '')) == 'hero' and getattr(i, 'purpose', '') != _gallery() for i in generated)
    has_hero = has_hero or any(getattr(i, 'place', None) == 'hero' for i in uploaded)
    from . import photo_picker as PP
    has_hero = has_hero or 'hero' in PP.picks_from_prompt(prompt)
    no_pictures = bool(_NO_PICTURES.search(customer_words(prompt)))
    hero = not has_hero and not no_pictures
    if has_hero:
        skipped.append({'role': 'hero', 'reason': 'the page already has a main picture'})
    elif no_pictures:
        skipped.append({'role': 'hero', 'reason': 'the customer asked for no pictures'})
    kit_files = getattr(core, 'logo_kit_files', None)
    uploaded_logo = '148ai-asset://logo' in (prompt or '') and not kit_files
    symbol = not kit_files and not uploaded_logo
    if kit_files:
        skipped.append({'role': 'symbol', 'reason': 'the site carries the logo kit: its own favicons and icons are used'})
    elif uploaded_logo:
        skipped.append({'role': 'symbol', 'reason': 'the customer uploaded a logo: nothing is drawn in its place'})
    lockup, panel = None, '#ffffff'
    if kit_files:
        import json
        from .brand_logo import svgpath
        lockup = svgpath.render(kit_files['brand/logo-light.svg'].decode('utf-8'), 1400)
        panel = json.loads(kit_files['brand/palette.json'])['light']['background']
    share = not uploaded_logo
    if uploaded_logo:
        skipped.append({'role': 'share', 'reason': 'the customer uploaded a logo: the share picture is left as on main'})
    return Needs(hero=hero, symbol=symbol, share=share, lockup=lockup, panel=panel, skipped=skipped)


def _gallery() -> str:
    from .a4 import GALLERY_PURPOSE
    return GALLERY_PURPOSE


def generate(provider, *, build_id: str, prompt: str, needs: Needs, translate) -> dict:
    """The pictures this site needs, at most MAX_SITE_IMAGES. Returns {'hero': (bytes, mime, w, h) | None, 'files': {path: (bytes, mime)},
    'report': {...}}. Every failure is in report['failed'] and report['fallbacks'] with its reason; nothing replaces a missing picture."""
    rep = {'provider': getattr(provider, 'name', type(provider).__name__), 'images': [], 'failed': [], 'fallbacks': [],
           'skipped': list(needs.skipped), 'cap': {'images': MAX_SITE_IMAGES, 'image_usd': str(MAX_IMAGE_USD), 'build_usd': str(MAX_BUILD_USD)}}
    out = {'hero': None, 'files': {}, 'report': rep}
    spend = {'quoted': Decimal('0'), 'calls': 0}
    wanted = [r for r in ROLES if getattr(needs, r)]
    try:
        english = english_for({'subject': subject_of(prompt)}, translate=translate, store=None, key='') if wanted else ''
    except Exception as exc:  # noqa: BLE001 -- no prompt, no picture: every wanted role falls back, said once each
        for role in wanted:
            rep['failed'].append({'role': role, 'reason': f'no English prompt: {type(exc).__name__}: {str(exc)[:160]}'})
            rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': 'the prompt could not be made'})
        return out
    symbol_png = None
    jobs = {'hero': (HERO_PURPOSE, hero_prompt, '16:9', 'hero'), 'symbol': ('brand symbol', symbol_prompt, '1:1', 'icon'),
            'share': ('link preview scene', share_prompt, '16:9', 'hero')}
    for role in wanted:
        purpose, make, ratio, place = jobs[role]
        note = {'role': role}
        try:
            data, mime = ask(provider, build_id=build_id, role=role, purpose=purpose, prompt=make(english), ratio=ratio, spend=spend, note=note)
            data, mime, w, h = checked(data, mime, role=role, place=place)
            if role == 'hero':
                out['hero'] = (data, mime, w, h)
            elif role == 'symbol':
                png = io.BytesIO()
                _open(data).convert('RGB').save(png, 'PNG')
                symbol_png = png.getvalue()
                out['files'].update({p: (b, 'image/png') for p, b in icons_from_symbol(symbol_png).items()})
            else:
                mark = needs.lockup if needs.lockup is not None else (_open(symbol_png) if symbol_png else None)
                out['files'][OG_PATH] = (share_image(data, mark, needs.panel), 'image/jpeg')
                note['mark'] = 'kit lockup' if needs.lockup is not None else ('generated symbol' if symbol_png else 'none')
        except Exception as exc:  # noqa: BLE001 -- recorded with its reason; the code-drawn result stays
            reason = f'{type(exc).__name__}: {str(exc)[:200]}'
            rep['failed'].append({'role': role, 'reason': reason, **({'quote': note['quote']} if 'quote' in note else {})})
            rep['fallbacks'].append({'role': role, 'kept': FALLBACK[role], 'reason': reason})
            continue
        rep['images'].append({**note, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    rep['cost'] = {'quoted_usd': str(spend['quoted']), 'calls': spend['calls'],
                   'actual_usd': 'not reported by the provider connector (the quote is its maximum)'}
    return out


def install(engine, *, request: dict, prompt: str, build_id: str, translate, provider_factory, env=None) -> str:
    """The worker's one call, before the asset plan (a4.install) so a generated hero is placed like any other. Returns the build prompt (with the
    hero's line when a hero was made). For any account but the owner's, or with the flag off, nothing happens and no provider is built."""
    if not site_art_enabled(request.get('user_id'), env):
        return prompt
    core = getattr(engine, 'core', engine)
    from .game_kit.builder import is_game_build
    if is_game_build(request) or not is_site(request.get('prompt') or prompt):
        core.site_art = {'skipped': [{'role': r, 'reason': 'not a website or landing page'} for r in ROLES]}
        return prompt
    try:
        needs = needs_for(core, prompt=prompt)
    except Exception as exc:  # noqa: BLE001 -- what the site lacks could not be read: nothing is asked, today's result stays
        reason = f'{type(exc).__name__}: {str(exc)[:200]}'
        core.site_art = {'skipped': [], 'failed': [], 'images': [],
                         'fallbacks': [{'role': r, 'kept': FALLBACK[r], 'reason': 'what the site lacks could not be read: ' + reason} for r in ROLES]}
        _LOG.warning('SITE_ART_FALLBACK build=%s %s', build_id, reason)
        return prompt
    try:
        provider = provider_factory() if any((needs.hero, needs.symbol, needs.share)) else None
        if provider is None and any((needs.hero, needs.symbol, needs.share)):
            raise SiteArtError('no image provider is configured')
    except Exception as exc:  # noqa: BLE001 -- not configured or the kill switch: every needed role keeps the code-drawn result
        reason = f'{type(exc).__name__}: {str(exc)[:200]}'
        core.site_art = {'skipped': needs.skipped, 'failed': [], 'images': [],
                         'fallbacks': [{'role': r, 'kept': FALLBACK[r], 'reason': reason} for r in ROLES if getattr(needs, r)]}
        _LOG.warning('SITE_ART_FALLBACK build=%s %s', build_id, reason)
        return prompt
    made = generate(provider, build_id=build_id, prompt=prompt, needs=needs, translate=translate) if provider is not None else \
        {'hero': None, 'files': {}, 'report': {'skipped': needs.skipped, 'failed': [], 'images': [], 'fallbacks': []}}
    core.site_art = made['report']
    if made['files']:
        core.repository_transform = SiteArtTransform(getattr(core, 'repository_transform', None), made['files'],
                                                     kit_og=getattr(core, 'logo_kit_files', None) is not None)
        made['report']['files'] = sorted(made['files'])
    if made['hero'] is not None:
        from .generated_images import GeneratedImage, add_generated, alt_text
        data, mime, w, h = made['hero']
        index = 1 + max((getattr(i, 'index', 0) for i in getattr(core, 'generated_images', None) or ()), default=0)
        hero = GeneratedImage(index=index, requirement_id=HERO_REQUIREMENT, purpose=HERO_PURPOSE, mime=mime, width=w, height=h,
                              sha256=hashlib.sha256(data).hexdigest(), alt=alt_text(prompt, HERO_PURPOSE, subject=subject_of(prompt)), data=data)
        prompt = add_generated(engine, [hero], prompt)
        made['report']['hero'] = {'marker': hero.marker, 'file': hero.uri}
    _LOG.info('SITE_ART build=%s images=%d failed=%d files=%d', build_id, len(made['report'].get('images', ())),
              len(made['report'].get('failed', ())), len(made['files']))
    return prompt
