"""The platform renders the content document with the section library, deterministically, and writes the repository.

`to_library(doc, sheet, ...)` turns the model's copy plus the fact sheet into the library's content: every fact slot
(phone, WhatsApp, e-mail, address, hours, the hero panel's facts, reviews, prices, images, the footer year) comes from
the sheet in the customer's own spans; the model's strings are copy. `render` refuses a design contract whose
fingerprint is not the one the route locked, and a stored document whose binds (brief, canon, contract, renderer) do
not match the build -- stale content never survives a brief change. `repository` writes the files: public/index.html,
content/site.json (the document with its binds), content/facts.json (what the fixed test asserts), a fixed stdlib
GET-only app.py (POST 405, no writes), a fixed tests/test_site.py and a platform-written .omni/project.json that covers
every acceptance id of the spec. app.py, tests/test_site.py and .omni/project.json are the same bytes in every round.

Fonts (warehouse 126): the route locks a pair from the font-pair library (omni_prod/typography) into the contract --
a display face for the headings and a body face -- in place of the Design line's one font (slice 1 used the body
font for the headings).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .. import channels as CH
from .. import section_library as L
from .. import typography as T
from ..g_apple import contract as C
from ..section_library import open_resources as OR
from ..section_library import site_plan as SP
from . import colour_roles
from . import legal as LEGAL

HERE = Path(__file__).resolve().parent
_LIBRARY_FILES = ('__init__.py', 'library.css', 'directions.json', 'icons.json', 'open_resources.py', 'vendor/manifest.json',
                  'site_plan.py', 'site_plans.json')        # 2026-12-01: a multi-page site's plan and its renderer
_TYPOGRAPHY_FILES = ('__init__.py', 'scripts.json', 'font_pairs.json')     # warehouse 126/129: the page's fonts
_CHANNEL_FILES = ('channels.py', 'channel_icons.py')          # warehouse 155: the registry and icons the page draws
_REF = re.compile(r'@price:\d{1,3}')
_TIME = re.compile(r'\d{1,2}:\d{2}')
PAGE = 'public/index.html'
SITE_JSON = 'content/site.json'
FACTS_JSON = 'content/facts.json'
PLATFORM_FILES = ('app.py', 'tests/test_site.py', '.omni/project.json', 'README.md', FACTS_JSON)


class SiteRenderDefect(RuntimeError):
    """The platform's own render is wrong (a contract or bind mismatch, a library error, a gate finding outside the
    model's copy). failure_code 'site_render_defect'; never repaired by the model."""


def renderer_version() -> str:
    h = hashlib.sha256()
    for name in _LIBRARY_FILES:
        h.update((Path(L.__file__).resolve().parent / name).read_bytes())
    for name in _TYPOGRAPHY_FILES:
        h.update((Path(T.__file__).resolve().parent / name).read_bytes())
    for name in _CHANNEL_FILES:
        h.update((Path(CH.__file__).resolve().parent / name).read_bytes())
    h.update((HERE.parent / 'design_system.py').read_bytes())       # how a design language draws a box (section_library.page)
    h.update((HERE / 'render.py').read_bytes())
    h.update((HERE / 'legal.py').read_bytes())                   # warehouse 127: the legal page's text
    return h.hexdigest()[:16]


RENDERER_VERSION = renderer_version()


# ---- the render contract -------------------------------------------------------------------------------------------
_DESIGN_LINE = re.compile(r'Design: style (?P<style>[\w-]+); (?P<colours>[^\n]*?); font (?P<font>[^;()\n]{1,200}?) \(')


def render_contract(prompt: str, palette: dict, fonts: dict | None = None,
                    variants: dict | None = None) -> tuple[dict, str]:
    """(contract, source). The brief's own contract when its Design line locks one (source 'brief': the G-APPLE gate
    holds the same object). A brief whose customer stated fewer than four colours locks none (the gate says NOT_RUN):
    the page then takes the roles of the colours the customer stated (colour_roles.roles) and completes the palette
    from the business category's catalogue palette: a stated pair fills primary and accent (a near-black or near-white
    one is the page), a description word ("כהה", "dark", "בהיר", "light") picks the palette's dark or light variant, and
    a colour answer in which nothing is known leaves the category's palette (source 'brief-primary+category' when the
    customer stated a colour, 'category+dark', 'category+light' or 'category' when only words). A brief with no Design line at
    all takes the category's catalogue palette (source 'category (no Design line)'); a palette without its four roles raises. `fonts` is the route's font pair (warehouse 126, typography.contract_fonts),
    locked into either contract. `variants` is the palette's declared dark and light variants (warehouse 125,
    vertical_palettes.variants_for); a description word without them raises."""
    try:
        return C.build(prompt, fonts), 'brief'
    except C.ContractError as first:
        block = (prompt or '').rsplit('--- Approved project brief', 1)
        m = _DESIGN_LINE.search(block[1] if len(block) == 2 else '')
        if m:
            r = colour_roles.roles(m['colours'], palette, variants)
            style, font = m['style'], m['font']
        else:
            # route stage 1 (2026-11-28): a brief with no Design line at all stated no colour and no style. The page takes
            # the business category's own palette -- the one design_colours would have written -- and says so in the
            # contract's source; a colour is never invented and the build no longer leaves the route (no_design_contract).
            r = {k: palette[k] for k in ('primary', 'accent', 'background', 'ink')}
            r.update(basis="no Design line: the business category's catalogue palette", source='category (no Design line)')
            style, font = 'clean', "system-ui, sans-serif"
        line = (f"\n--- Approved project brief\nDesign: style {style}; primary colour {r['primary']}; palette "
                f"{r['primary']}, {r['accent']}, {r['background']}, {r['ink']} (primary, accent, background, text: "
                f"{r['basis']}); font {font} (load it from Google Fonts with a system fallback)")
        return C.build(line, fonts), r['source']


def stated_roles(prompt: str, palette: dict, variants: dict | None = None) -> dict:
    """{role: colour} the customer's own colour answer decided (colour_roles.roles(...)['stated']), for a brief whose Design
    line did not lock a four-colour contract; {} when it has no Design line. The same function render_contract calls, so the
    website crew keeps what the table's page would have kept."""
    block = (prompt or '').rsplit('--- Approved project brief', 1)
    m = _DESIGN_LINE.search(block[1] if len(block) == 2 else '')
    return dict(colour_roles.roles(m['colours'], palette, variants)['stated']) if m else {}


# ---- the document as the library's content --------------------------------------------------------------------------
def _sub(text: str, sheet) -> str:
    """A copy string with each @price:N replaced by the customer's own price span."""
    def one(m):
        price = sheet.price(m.group(0))
        if price is None:
            raise SiteRenderDefect(f'{m.group(0)} reached the renderer without a price in the sheet')
        return price['span']
    return _REF.sub(one, text)


def shown(text: str, sheet) -> str:
    """A copy string as the page will show it, before the render: each @price:N the sheet holds becomes what _sub
    writes in its place (the customer's own span), so the validator measures a field on the text the section library
    measures (site_content/validate.py). A reference the sheet does not hold stays as written: the validator reports
    it (REF_UNKNOWN) and the renderer never receives it."""
    return _REF.sub(lambda m: _sub(m.group(0), sheet) if sheet.price(m.group(0)) is not None else m.group(0), text)


def _head(s: dict, key: str, sheet, outline_titles: dict) -> dict:
    out = {'title': _sub(s['title'], sheet)}
    eyebrow = outline_titles.get(key) or s.get('eyebrow')
    if eyebrow:
        out['eyebrow'] = _sub(eyebrow, sheet)
    if s.get('lead'):
        out['lead'] = _sub(s['lead'], sheet)
    return out


def _item_images(sheet, prefix: str, count: int) -> dict:
    """{'item_images': [image | None per item]} when the sheet holds a picture for at least one item of this list (sheet.images 'service1', 'step2', ...,
    set by the site art's second pass, after the document was written); {} otherwise, so a page without them is byte for byte as before."""
    pics = [sheet.images.get(f'{prefix}{n + 1}') for n in range(count)]
    return {'item_images': [dict(p) if p else None for p in pics]} if any(pics) else {}


def to_library(doc: dict, sheet, *, direction: str, year: str, outline_titles: dict,
               order: list[str] | None = None, legal: bool = False, placement: str | None = None,
               hero_art: str | None = None, motion_pack: bool = False, menu_accordion: bool = False, menu_fold: bool = True) -> dict:
    """The section library's content dict: the model's copy, the sheet's facts. `legal`: the site has a legal page
    (warehouse 127), and the footer links to it. `hero_art` (the website crew's design brief): the hero's drawing, one of
    section_library.ARTS or 'none'; without it the hero takes its direction's drawing, as it always did."""
    sec = doc['sections']
    name = sheet.name or doc['name']
    c: dict = {'name': name, 'title': f"{name} – {_sub(doc['tagline'], sheet)}",
               'description': _sub(doc['description'], sheet), 'tagline': _sub(doc['tagline'], sheet), 'year': year,
               'direction': direction, 'phone': sheet.phone}
    typed = getattr(sheet, 'name_as_typed', None)
    if typed and typed != name and name == sheet.name:      # the quotes were taken off the shown name: the layout keeps main's seed (no key otherwise)
        c['layout_seed'] = typed
    brand = sheet.images.get('icon')
    if brand:       # the header's brand slot: the customer's logo or the generated icon
        c['brand_image'] = dict(brand)       # an empty alt (the uploaded logo) is decorative: the name is beside it
    if legal:
        c['legal_href'] = LEGAL.HREF
    c['motion'] = 'scroll'          # 2026-11-30: GSAP scroll effects (reduced motion: none); the sections fade in after the first scroll
    if motion_pack:                 # 2026-12-21 (OMNI_SITE_MOTION=owner, the owner's account): site_motion.py; no key at all for any other build
        c['motion_pack'] = True
    if menu_accordion and menu_fold:     # 2026-12-25 (OMNI_SITE_ART=owner, the owner's account, a food business: site_art.menu_folds): the price list folds by group; no key at all for any other build
        c['menu_accordion'] = True
    if placement:
        c['placement'] = placement
    for key in ('whatsapp', 'email', 'address'):
        if getattr(sheet, key):
            c[key] = getattr(sheet, key)
    if len(sheet.phones) > 1:                  # route stage 1: every phone, main first, with the customer's own words
        c['phones'] = [dict(p) for p in sheet.phones]
    if sheet.hours:
        c['hours'] = ' · '.join(sheet.hours)
    if doc.get('layout'):
        c['layout'] = dict(doc['layout'])
    h = sec['hero']
    hero = {k: _sub(h[k], sheet) for k in ('eyebrow', 'title', 'lead', 'cta', 'note', 'panel_label') if h.get(k)}
    if h.get('panel_figure'):
        hero['panel_figure'] = h['panel_figure']['value']
        hero['panel_caption'] = _sub(h['panel_figure']['caption'], sheet)
    facts = []
    if sheet.hours:
        facts.append(('שעות', ' · '.join(sheet.hours)))
    if sheet.address:
        facts.append(('כתובת', sheet.address))
    facts.append(('טלפון', sheet.phone, L.tel(sheet.phone)))
    page = getattr(sheet, 'page', None)
    if page is not None:       # warehouse 122: the customer's words for the category's required fields, then its marked defaults
        facts.extend(page.rows('he'))
    hero['panel_facts'] = facts
    if sheet.images.get('hero'):
        hero['image'] = dict(sheet.images['hero'])
    video = getattr(sheet, 'video', None)
    if video and hero.get('image'):         # OMNI_SITE_VIDEO=owner: the hero picture is the poster, the clip plays on a phone too (section_library.hero_video)
        hero['video'], hero['video_phones'] = dict(video), True
        if getattr(sheet, 'video_portrait', None):       # the 9:16 clip a phone held upright plays instead
            hero['video_portrait'] = dict(sheet.video_portrait)
    if hero_art:
        hero['art'] = hero_art
    c['hero'] = hero
    if getattr(sheet, 'logo_kit', False):        # the generated logo kit (logo_picker): header logo, favicons, share image
        c['brand_kit'] = True
    credits = [dict(i['credit']) for k, i in sheet.images.items() if i.get('credit')]
    if credits:                                  # Unsplash photos: "Photo by X on Unsplash", in the footer
        c['photo_credits'] = credits
    if 'stats' in sec:
        c['stats'] = [(i['value'], _sub(i['label'], sheet)) for i in sec['stats']['items']]
        if sec['stats'].get('label'):
            c['stats_label'] = _sub(sec['stats']['label'], sheet)
    if 'services' in sec:
        s = sec['services']
        c['services'] = {**_head(s, 'services', sheet, outline_titles),
                         'items': [(_sub(i['title'], sheet), _sub(i['desc'], sheet)) for i in s['items']],
                         **_item_images(sheet, 'service', len(s['items']))}
    if 'about' in sec:
        s = sec['about']
        about = {**_head(s, 'about', sheet, outline_titles), 'paragraphs': [_sub(p, sheet) for p in s['paragraphs']]}
        if s.get('facts'):
            about['facts'] = [(_sub(f['label'], sheet), _sub(f['value'], sheet)) for f in s['facts']]
        if sheet.images.get('story'):
            about['image'] = dict(sheet.images['story'])
        c['about'] = about
    if 'process' in sec:
        s = sec['process']
        c['process'] = {**_head(s, 'process', sheet, outline_titles),
                        'steps': [(_sub(i['title'], sheet), _sub(i['desc'], sheet)) for i in s['steps']],
                        **_item_images(sheet, 'step', len(s['steps']))}
    if 'faq' in sec:
        s = sec['faq']
        c['faq'] = {**_head(s, 'faq', sheet, outline_titles),
                    'items': [(_sub(i['q'], sheet), _sub(i['a'], sheet)) for i in s['items']]}
    if 'cta' in sec:
        c['cta'] = {'title': _sub(sec['cta']['title'], sheet),
                    **({'text': _sub(sec['cta']['text'], sheet)} if sec['cta'].get('text') else {})}
    if 'testimonials' in sec:
        s = sec['testimonials']
        items = []
        for ref in s['items']:
            r = sheet.review(ref)
            if r is None:
                raise SiteRenderDefect(f'{ref} reached the renderer without a review in the sheet')
            items.append({'text': r['text'], 'name': r['author']})
        c['testimonials'] = {**_head(s, 'testimonials', sheet, outline_titles), 'items': items}
    if 'pricelist' in sec:
        s = sec['pricelist']
        groups = []
        for gi, g in enumerate(s['groups']):
            items = []
            for ii, i in enumerate(g['items']):
                price = sheet.price(i['price'])
                if price is None:
                    raise SiteRenderDefect(f"{i['price']} reached the renderer without a price in the sheet")
                dish = sheet.images.get(f'dish{gi + 1}_{ii + 1}')     # the dish's picture (site_art's second pass, OMNI_SITE_ART=owner); none: the row is as before
                items.append({'name': _sub(i['name'], sheet), 'price': price['span'],
                              **({'desc': _sub(i['desc'], sheet)} if i.get('desc') else {}), **({'image': dict(dish)} if dish else {})})
            groups.append({'title': _sub(g['title'], sheet), 'items': items})
        c['pricelist'] = {**_head(s, 'pricelist', sheet, outline_titles), 'groups': groups}
    if 'contact' in sec:
        s = sec['contact']
        contact = _head(s, 'contact', sheet, outline_titles)
        if s.get('topics') and sheet.whatsapp:
            contact['topics'] = [_sub(t, sheet) for t in s['topics']]
        c['contact'] = contact
    keys = list(order) if order is not None else [k for k, _ in L.ORDER]       # the menu follows the page
    if CH.enabled():       # warehouse 155: the customer's channels as icons (footer, contact section), navigation as icons
        try:
            c['channel_ui'] = {'items': [CH.check(dict(e)) for e in sheet.channels], 'lang': 'he'}
        except CH.ChannelError as exc:
            raise SiteRenderDefect(f'the fact sheet holds a channel the registry refuses: {exc}') from exc
    c['nav'] = [(k, outline_titles.get(k) or _sub(sec[k]['nav'], sheet)) for k in keys if k in sec and k in _NAV]
    if menu_accordion:      # the owner's account (OMNI_SITE_ART=owner): a small line that says the title again is left out (2026-12-25)
        for key, value in list(c.items()):
            if isinstance(value, dict) and value.get('eyebrow') and value.get('title') and _same_words(value['eyebrow'], value['title']):
                c[key] = {k: v for k, v in value.items() if k != 'eyebrow'}
    return c


_SENTENCE_MARKS = re.compile(r'[.,:;!?\'"\u05f3\u05f4()\[\]\u00ab\u00bb\u201c\u201d\u201e\u2013\u2014\u00b7\u05be-]')


def _same_words(a: str, b: str) -> bool:
    """The eyebrow and the title say the same: equal after case, spaces and the marks of a sentence are put aside ("תפריט" and "תפריט:").
    A symbol that says something stays (C++, 100%, 50₪: the review of #999), so a line that differs by it is kept."""
    def norm(s: str) -> str:
        return ' '.join(_SENTENCE_MARKS.sub(' ', s or '').lower().split())
    return bool(norm(a)) and norm(a) == norm(b)


_NAV = ('services', 'pricelist', 'about', 'process', 'testimonials', 'faq', 'contact')


def binds(sheet, contract: dict, year: str, site_kind: str | None = None) -> dict:
    """What a stored document is bound to. `site_kind` (OMNI_SITE_PAGES=on): the kind of site the route chose; without
    it the binds are what they were."""
    out = {'brief': sheet.prompt_sha256, 'canon': sheet.canon_hash, 'contract': contract['fingerprint'],
           'renderer': RENDERER_VERSION, 'year': year}
    if site_kind is not None:
        out['site'] = site_kind
    return out


def render(doc: dict, sheet, contract: dict, *, expect_fp: str, direction: str, year: str, outline_titles: dict,
           order: list[str] | None, windows, legal: bool = False, placement: str | None = None,
           hero_art: str | None = None, design_css: str | None = None, motion_pack: bool = False,
           menu_accordion: bool = False, menu_fold: bool = True) -> tuple[str, list[str]]:
    """(html, skipped). The contract must be the one the route locked; `windows` are the route's approved windows
    (Route.windows: the library renders them); `legal`: the business has a domain, so the footer links to the legal
    page; `hero_art`: the website crew's hero drawing (to_library); `design_css`: its page developer's design layer
    (section_library.page). Anything the library refuses is a platform defect, raised as SiteRenderDefect -- never filled in."""
    if contract.get('fingerprint') != expect_fp:
        raise SiteRenderDefect(f"design contract {contract.get('fingerprint')} is not the route's {expect_fp}")
    content = to_library(doc, sheet, direction=direction, year=year, outline_titles=outline_titles, order=order,
                         legal=legal, placement=placement, hero_art=hero_art, motion_pack=motion_pack, menu_accordion=menu_accordion, menu_fold=menu_fold)
    try:
        return L.page(content, contract, order=order, windows=windows, design_css=design_css)
    except (KeyError, ValueError, TypeError) as exc:
        raise SiteRenderDefect(f'the section library refused the content: {type(exc).__name__}: {exc}') from exc


class Rendered:
    """What one render of the document gives: the home page, what the library left out, and -- for a multi-page site --
    the other pages ({repository path: html}), the resolved plan, the pictures the plan placed and the sections the
    library said it left out of each page. A one-page site has no plan and no other pages."""

    def __init__(self, html: str, skipped: list[str], *, pages: dict | None = None, plan: dict | None = None,
                 images: list | None = None, absent: dict | None = None, why_one_page: str | None = None):
        self.html, self.skipped = html, skipped
        self.pages, self.plan = dict(pages or {}), plan
        self.images, self.absent, self.why_one_page = list(images or ()), dict(absent or {}), why_one_page

    @property
    def every(self) -> dict:
        """{repository path: html} of every page of the site, the home page first."""
        return {PAGE: self.html, **self.pages}

    @property
    def files(self) -> list[str]:
        """The site's page files in the menu's order (['index.html'] for a one-page site)."""
        return [p['file'] for p in self.plan['pages']] if self.plan else [SP.HOME_FILE]


def render_site(doc: dict, sheet, contract: dict, *, site_kind: str | None, expect_fp: str, direction: str, year: str,
                outline_titles: dict, order: list[str] | None, windows, legal: bool = False,
                placement: str | None = None, hero_art: str | None = None, design_css: str | None = None,
                motion_pack: bool = False, menu_accordion: bool = False, menu_fold: bool = True) -> Rendered:
    """The site of a document. Without a site kind (OMNI_SITE_PAGES off), for the landing kind, and for a business whose
    content does not fill two inner pages, this is render(): the one page, byte for byte. Otherwise every page of the
    resolved plan (section_library.site_plan), from the same content and the same contract."""
    if site_kind is None:
        html, skipped = render(doc, sheet, contract, expect_fp=expect_fp, direction=direction, year=year,
                               outline_titles=outline_titles, order=order, windows=windows, legal=legal, placement=placement,
                               hero_art=hero_art, design_css=design_css, motion_pack=motion_pack, menu_accordion=menu_accordion, menu_fold=menu_fold)
        return Rendered(html, skipped)
    if expect_fp != contract.get('fingerprint'):         # the contract the route locked, as in render()
        raise SiteRenderDefect(f"design contract {contract.get('fingerprint')} is not the route's {expect_fp}")
    content = to_library(doc, sheet, direction=direction, year=year, outline_titles=outline_titles, order=order,
                         legal=legal, placement=placement, hero_art=hero_art, motion_pack=motion_pack, menu_accordion=menu_accordion, menu_fold=menu_fold)
    try:
        plan = SP.resolve(site_kind, content)
        if plan is None:
            html, skipped = L.page(content, contract, order=order, windows=windows, design_css=design_css)
            return Rendered(html, skipped, why_one_page=SP.why_one_page(site_kind, content))
        pages, left = SP.site_pages(content, contract, plan, windows=windows, design_css=design_css)
    except (KeyError, ValueError, TypeError) as exc:
        raise SiteRenderDefect(f'the section library refused the content: {type(exc).__name__}: {exc}') from exc
    # what the one-page render reports: a section with no content, by its key; the library's notes, each once
    skipped = [k for k, _ in L.ORDER if not content.get(k)]
    for notes in left.values():
        skipped += [s for s in notes if s not in skipped]
    absent = {f: sorted({s.split(':', 1)[0] for s in notes}) for f, notes in left.items()}
    return Rendered(pages[SP.HOME_FILE], skipped, plan=plan, absent=absent, images=SP.planned_images(content, plan),
                    pages={SP.PUBLIC + f: h for f, h in pages.items() if f != SP.HOME_FILE})


def structure(files: dict, rendered: Rendered, *, transformed: bool = False) -> dict | None:
    """The structure gate on a built repository (section_library.site_plan.check_site), None for a one-page site.
    `transformed`: the files went through the repository transform (a picture's address is no longer the one the renderer
    wrote), so the pictures are counted and not matched."""
    if rendered.plan is None:
        return None
    return SP.check_site(files, rendered.plan, images=None if transformed else rendered.images, absent=rendered.absent,
                         extra_pages=(LEGAL.HREF,))


def legal_files(doc: dict, sheet, contract: dict, html: str, *, domain: dict | None, direction: str, year: str,
                outline_titles: dict, order: list[str] | None, script: str | None) -> dict[str, str]:
    """The legal page and its data ({} without a domain), from the rendered home page: what the site collects is read
    from it. The same facts as the home page, so a repair round that re-renders the home page re-writes these too."""
    if domain is None:
        return {}
    content = to_library(doc, sheet, direction=direction, year=year, outline_titles=outline_titles, order=order,
                         legal=True)
    try:
        return LEGAL.files(domain, content, html, contract, script=script)
    except (KeyError, ValueError, TypeError) as exc:
        raise SiteRenderDefect(f'the legal page was refused: {type(exc).__name__}: {exc}') from exc


def check_binds(stored: dict, expected: dict) -> None:
    if stored != expected:
        diff = sorted(k for k in set(stored) | set(expected) if stored.get(k) != expected.get(k))
        raise SiteRenderDefect(f'content/site.json is bound to another build ({", ".join(diff)} differ): stale content '
                               'is never rendered')


# ---- the repository ---------------------------------------------------------------------------------------------------
APP_PY = '''"""The site's server (written by 148AI, the same in every build): the standard library only. GET / and
/index.html serve public/index.html, /legal.html serves public/legal.html when the build has one, and the six script
and style files of the section library (/assets/<name>, a fixed list) are served from public/assets/ when the build
has them; the files the build carries under assets/ (the logo kit, the photos) are served with their type, and nothing
outside assets/ is ever served; every other path is 404; every method that would send data is 405. Nothing a visitor
sends is read or stored; the server writes nothing. Each request is logged to stderr."""
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PAGES = {"/": "index.html", "/index.html": "index.html", "/legal.html": "legal.html"}
ASSETS = {"gsap.min.js": "application/javascript", "ScrollTrigger.min.js": "application/javascript",
          "motion.js": "application/javascript", "map.js": "application/javascript", "menu.js": "application/javascript", "menu.css": "text/css",
          "leaflet.js": "application/javascript", "leaflet.css": "text/css"}
TYPES = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
TYPES[".mp4"] = "video/mp4"      # warehouse 137: the hero's background video, a file the build carries


class Handler(BaseHTTPRequestHandler):
    server_version = "148ai-site/1"

    def _asset(self, body, path):
        folder = os.path.realpath(os.path.join(ROOT, "assets"))
        full = os.path.realpath(os.path.join(ROOT, path.lstrip("/")))
        kind = TYPES.get(os.path.splitext(full)[1].lower())
        if kind is None or not full.startswith(folder + os.sep) or not os.path.isfile(full):
            return self._missing(body)
        with open(full, "rb") as fh:
            data = fh.read()
        span = self._span(len(data))
        if span is False:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % len(data))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200 if span is None else 206)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        if span is not None:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (span[0], span[1], len(data)))
            data = data[span[0]:span[1] + 1]
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if body:
            self.wfile.write(data)

    def _span(self, size):
        """None: the whole file (no Range, or not one single bytes range). (first, last): a 206. False: a 416. An iPhone plays a video only if this answers (warehouse 137)."""
        m = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", (self.headers.get("Range") or "").strip())
        if not m or not (m.group(1) or m.group(2)):
            return None
        first, last = m.groups()
        if first:
            start, end = int(first), (int(last) if last else size - 1)
            return False if (start >= size or start > end) else (start, min(end, size - 1))
        n = int(last)
        return False if (n == 0 or size == 0) else (max(0, size - n), size - 1)

    def _missing(self, body):
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "9")
        self.end_headers()
        if body:
            self.wfile.write(b"not found")

    def _page(self, body):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        ctype = "text/html; charset=utf-8"
        page = os.path.join(ROOT, "public", PAGES.get(path, "-"))
        known = path in PAGES
        if path.startswith("/assets/"):
            name = path[len("/assets/"):]
            if name not in ASSETS:
                return self._asset(body, path)
            page, known, ctype = os.path.join(ROOT, "public", "assets", name), True, ASSETS[name] + "; charset=utf-8"
        if not known or not os.path.isfile(page):
            return self._missing(body)
        with open(page, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if body:
            self.wfile.write(data)

    def do_GET(self):
        self._page(True)

    def do_HEAD(self):
        self._page(False)

    def _refuse(self):
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_PUT = do_PATCH = do_DELETE = _refuse

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\\n" % (self.address_string(), fmt % args))


def make_server(port):
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    make_server(int(os.environ.get("PORT", "8000"))).serve_forever()
'''

TEST_SITE = '''"""The site's tests (written by 148AI, the same in every build): they read content/facts.json -- the facts the
customer gave, the customer's section names in order, the design contract's token -- and check the page the server
serves. Nothing here is written by a model."""
import html
import json
import os
import re
import threading
import unittest
import urllib.error
import urllib.request

import app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTS = json.load(open(os.path.join(ROOT, "content", "facts.json"), encoding="utf-8"))


def visible(page):
    page = re.sub(r"(?s)<(script|style)\\b.*?</\\1>", " ", page)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", page)).split())


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        with urllib.request.urlopen(cls.base + "/", timeout=10) as r:
            cls.status, cls.ctype, cls.page = r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")
        # what a visitor reads: the body only (the head's JSON-LD and meta tags repeat the facts), scripts removed
        cls.text = visible(cls.page.split("</head>", 1)[-1])
        main = re.search(r"(?s)<main\\b.*?</main>", cls.page)
        cls.main = visible(main.group(0)) if main else ""

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_the_home_page_is_served_right_to_left_and_responsive(self):
        self.assertEqual(self.status, 200)
        self.assertIn("text/html", self.ctype)
        self.assertIn('<html lang="he" dir="rtl">', self.page)
        self.assertIn('name="viewport"', self.page)

    def test_every_fact_the_customer_gave_is_shown_as_written(self):
        missing = [s for s in FACTS["spans"] if " ".join(s.split()) not in self.text]
        self.assertEqual(missing, [])

    def test_the_customers_sections_are_in_the_customers_order(self):
        # read inside <main>: the header menu lists every name in order whatever the sections' order is
        at = [self.main.find(name) for name in FACTS["order"]]
        self.assertNotIn(-1, at)
        self.assertEqual(at, sorted(at))

    def test_the_page_carries_the_design_contract(self):
        if FACTS["contract_token"]:
            self.assertIn(FACTS["contract_token"], self.page)

    def test_the_legal_page_is_served_when_the_build_has_one_and_the_home_page_links_to_it(self):
        has = os.path.isfile(os.path.join(ROOT, "public", "legal.html"))
        linked = 'href="legal.html"' in self.page
        self.assertEqual(has, linked)
        try:
            with urllib.request.urlopen(self.base + "/legal.html", timeout=10) as r:
                legal = r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as caught:
            legal = caught.code, ""
        if has:
            self.assertEqual(legal[0], 200)
            self.assertIn("זה לא ייעוץ משפטי", visible(legal[1]))
        else:
            self.assertEqual(legal[0], 404)

    def test_the_files_the_build_carries_are_served_as_files_and_nothing_else_is(self):
        folder = os.path.join(ROOT, "assets")
        kinds = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
        kinds[".mp4"] = "video/mp4"
        for base, _dirs, names in os.walk(folder):
            for name in names:
                rel = os.path.relpath(os.path.join(base, name), ROOT).replace(os.sep, "/")
                with urllib.request.urlopen(self.base + "/" + rel, timeout=10) as r:
                    self.assertEqual((r.status, r.headers.get("Content-Type")), (200, kinds[os.path.splitext(name)[1]]))
        for outside in ("/app.py", "/assets/../app.py", "/assets/%2e%2e/app.py", "/content/site.json"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(self.base + outside, timeout=10)
            self.assertEqual(caught.exception.code, 404)

    def test_nothing_a_visitor_sends_is_accepted(self):
        for method in ("POST", "PUT", "DELETE"):
            req = urllib.request.Request(self.base + "/", data=b"x=1", method=method)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(caught.exception.code, 405)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + "/api/records", timeout=10)
        self.assertEqual(caught.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
'''

README = '''# {name}

אתר תדמית שנבנה ב-148AI מתוך מסמך תוכן מאומת (`content/site.json`) וספריית הסקשנים של הפלטפורמה.

- `public/index.html` -- העמוד, כפי שהשרת מגיש אותו.
- `app.py` -- שרת בספרייה הסטנדרטית בלבד: GET בלבד, שום דבר לא נשמר.
- `tests/test_site.py` -- בדיקות שהעובדות שנתתם מופיעות בעמוד כפי שכתבתם אותן.
'''


# the line of the fixed server that lists the pages it serves (read from APP_PY itself, never written twice)
_PAGES_LINE = next((line for line in APP_PY.splitlines(keepends=True) if line.startswith('PAGES = {')), '')
_TEXT_LINE = '        cls.text = visible(cls.page.split("</head>", 1)[-1])\n'
_BEFORE_TEST = '    def test_nothing_a_visitor_sends_is_accepted(self):\n'
# A multi-page site's fixed tests: the facts are read from every page of the site, and two tests are added.
_SITE_TEXT = '''        cls.pages = {"index.html": cls.page}
        for name in FACTS["pages"]:
            if name != "index.html":
                with urllib.request.urlopen(cls.base + "/" + name, timeout=10) as r:
                    cls.pages[name] = r.read().decode("utf-8")
        # what a visitor reads anywhere on the site: a fact is shown on the page its section is on
        cls.text = " ".join(visible(p.split("</head>", 1)[-1]) for p in cls.pages.values())
'''
_SITE_TESTS = '''    def test_every_page_of_the_site_has_one_heading_and_the_whole_menu_with_itself_marked(self):
        names = FACTS["pages"]
        self.assertEqual(sorted(self.pages), sorted(names))
        for name, page in self.pages.items():
            self.assertEqual(len(re.findall(r"<h1\\b", page)), 1, name)
            header = re.search(r"(?s)<header\\b.*?</header>", page).group(0)
            menu = re.search(r'(?s)<nav class="nav"[^>]*>(.*?)</nav>', header).group(1)
            self.assertEqual(re.findall(r'<a href="([^"]+)"', menu), names, name)
            self.assertEqual(re.findall(r'<a href="([^"]+)" class="is-current" aria-current="page"', menu), [name], name)

    def test_every_internal_link_of_every_page_is_served(self):
        for name, page in self.pages.items():
            for href in sorted(set(re.findall(r'<a\\b[^>]*\\bhref="([^"#:]+)(?:#[^"]*)?"', page))):
                with urllib.request.urlopen(self.base + "/" + href, timeout=10) as r:
                    self.assertEqual(r.status, 200, name + " -> " + href)

'''


def app_py(files: list[str]) -> str:
    """The site's server: APP_PY as it is for a one-page site; for a multi-page site, the same server with the site's
    other pages added to the fixed list it serves (nothing else changes: GET only, every other path 404)."""
    extra = [f for f in files if f != SP.HOME_FILE]
    if not extra:
        return APP_PY
    if not _PAGES_LINE.endswith('}\n') or APP_PY.count(_PAGES_LINE) != 1:
        raise SiteRenderDefect('the fixed server no longer holds its list of pages: a multi-page site cannot be served')
    more = ''.join(f', "/{f}": "{f}"' for f in extra)
    return APP_PY.replace(_PAGES_LINE, _PAGES_LINE[:-2] + more + '}\n')


def test_site(files: list[str]) -> str:
    """The site's fixed tests: TEST_SITE as it is for a one-page site; for a multi-page site the facts are read from
    every page, and every page must have one heading, the whole menu with itself marked, and only links that are served."""
    if files == [SP.HOME_FILE]:
        return TEST_SITE
    if TEST_SITE.count(_TEXT_LINE) != 1 or TEST_SITE.count(_BEFORE_TEST) != 1:
        raise SiteRenderDefect('the fixed tests no longer hold the lines a multi-page site extends')
    return TEST_SITE.replace(_TEXT_LINE, _SITE_TEXT).replace(_BEFORE_TEST, _SITE_TESTS + _BEFORE_TEST)


test_site.__test__ = False          # a builder of the site's tests, not a test of this repository


def facts_json(sheet, spec_ids: list[str], contract: dict, order_names: list[str], files: list[str] | None = None) -> str:
    token = f"--color-primary: {contract['tokens']['--color-primary']}"
    data = {'spans': sheet.spans(), 'order': order_names, 'contract_token': token, 'acceptance_ids': spec_ids}
    if files and files != [SP.HOME_FILE]:
        data['pages'] = list(files)             # a multi-page site: its pages, in the menu's order
    return json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + '\n'


def project_json(sheet, spec_ids: list[str], contract: dict, pages: dict | None = None) -> str:
    """The build and verification contract: one verify entry (the fixed tests) covering every acceptance id, and a
    behaviour plan of the three kinds a content-only site has (data_read, responsive, api_smoke). `pages` ({file: html},
    a multi-page site, the home page first): each fact is then asserted on the first page that shows it, one data_read
    step per page, and a fact no page shows raises."""
    # each fact as the library writes it in a text node (L.e: "250 ₪" keeps its shekel sign with a no-break space);
    # a time range is wrapped in <bdi> on the page, so it is asserted by the fixed tests on the visible text instead
    literal = [L.e(s) for s in sheet.spans() if not _TIME.search(s)]
    token = f"--color-primary: {contract['tokens']['--color-primary']}"
    home, more = literal, []
    if pages and len(pages) > 1:
        shown = {f: [s for s in literal if s in html] for f, html in pages.items()}
        nowhere = [s for s in literal if not any(s in v for v in shown.values())]
        if nowhere:
            raise SiteRenderDefect(f'facts the customer gave are on no page of the site: {nowhere[:6]}')
        home, seen = shown[SP.HOME_FILE], set(shown[SP.HOME_FILE])
        for n, (f, spans) in enumerate([(f, shown[f]) for f in pages if f != SP.HOME_FILE], 1):
            first = [s for s in spans if s not in seen]
            seen.update(first)
            more.append({'id': f'P{n}', 'kind': 'data_read', 'acceptance_ids': spec_ids, 'method': 'GET', 'path': f'/{f}',
                         'expect_status': 200, 'expect_text_contains': first + [token]})
    steps = [
        {'id': 'S1', 'kind': 'data_read', 'acceptance_ids': spec_ids, 'method': 'GET', 'path': '/',
         'expect_status': 200, 'expect_text_contains': home + [token]},
        {'id': 'S2', 'kind': 'responsive', 'acceptance_ids': spec_ids, 'method': 'GET', 'path': '/',
         'expect_status': 200, 'expect_text_contains': ['name="viewport"', 'width=device-width']},
        {'id': 'S3', 'kind': 'api_smoke', 'acceptance_ids': spec_ids, 'method': 'GET', 'path': '/',
         'expect_status': 200},
        *more,
    ]
    data = {'schema_version': 2, 'runtime': 'python:3.11-slim', 'start': ['python', 'app.py'], 'port': 8000,
            'health_path': '/', 'build': [['python', '-m', 'compileall', '-q', '.']],
            'verify': [{'name': 'site tests', 'argv': ['python', '-m', 'pytest', '-q', 'tests'],
                        'acceptance_ids': spec_ids}],
            'site_route': 'section_library/1',
            'web_saas_acceptance': {'product_family': 'managed_web_saas_v1',
                                    'required_kinds': ['data_read', 'responsive', 'api_smoke'],
                                    'personas': [{'id': 'visitor', 'steps': steps}]}}
    return json.dumps(data, ensure_ascii=False, indent=1) + '\n'


def site_json(doc: dict, bound: dict) -> str:
    return json.dumps({'document': doc, 'binds': bound}, ensure_ascii=False, indent=1, sort_keys=True) + '\n'


DESIGN_JSON = 'content/design.json'
DESIGN_SCHEMA = '148ai.design_css/1'


def design_json(record: dict) -> str:
    """The website crew's stylesheet as the repository keeps it: {'css': {group: css}, 'revisions': rounds spent with the
    page developer, 'brief': the design brief's fingerprint}. A repair round re-renders from it; a build resumed after a crash
    reads it back (read_design)."""
    return json.dumps({'schema': DESIGN_SCHEMA, **record}, ensure_ascii=False, indent=1, sort_keys=True) + '\n'


def read_design(text: str | None) -> dict:
    """The record design_json wrote; a missing, unreadable or foreign file raises (never an empty stylesheet)."""
    try:
        data = json.loads(text or '')
    except ValueError as exc:
        raise SiteRenderDefect(f'{DESIGN_JSON} is missing or is not JSON: {exc}') from exc
    if not isinstance(data, dict) or data.get('schema') != DESIGN_SCHEMA or not isinstance(data.get('css'), dict):
        raise SiteRenderDefect(f'{DESIGN_JSON} is not a {DESIGN_SCHEMA} record')
    return data


def repository(doc: dict, sheet, html: str, *, spec, contract: dict, bound: dict, order_names: list[str],
               legal: dict[str, str] | None = None, site: Rendered | None = None, design: dict | None = None) -> dict:
    """The build's files. `legal`: the legal page and its data (legal_files), written beside the home page. `site`
    (render_site): a multi-page site's other pages are written beside it, the fixed server serves them and the fixed
    tests read them; without it, or for a one-page site, every file is what it was. `design`: the website crew's stylesheet
    (design_json's record), written as content/design.json; without it nothing is added."""
    ids = [a.id for a in spec.acceptance]
    name = sheet.name or doc['name']
    files = site.files if site is not None else [SP.HOME_FILE]
    others = dict(site.pages) if site is not None else {}
    by_file = {SP.HOME_FILE: html, **{p[len(SP.PUBLIC):]: h for p, h in others.items()}}
    return {'app.py': app_py(files), PAGE: html, **others, SITE_JSON: site_json(doc, bound),
            FACTS_JSON: facts_json(sheet, ids, contract, order_names, files), 'tests/test_site.py': test_site(files),
            '.omni/project.json': project_json(sheet, ids, contract, {f: by_file[f] for f in files}),
            'README.md': README.format(name=name),
            **OR.site_files(''.join(by_file.values())), **(legal or {}),
            **({DESIGN_JSON: design_json(design)} if design is not None else {})}
