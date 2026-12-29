"""148AI section library (the owner, 2026-11-20: "תכין את הסקשנים אתה אבל ברמה הכי גבוהה שיש"; "המטרה שלך זה רמה בין
לאומית"; "צריך להכין את זה בנושאים כללים ... לא רק לעורכי דין").

Business sites were written from scratch by the model every time and came out bare (bld_b0eb47a5, the law-firm site:
"רמה נמוכה"). Tools that produce professional sites do not let the model design from nothing: the model assembles
designed sections and fills them with the customer's content. This module is that library, for every kind of business.

* Every section is a function from the customer's content to HTML. Every string is escaped; nothing is invented:
  a section whose content was not given is not rendered (`page` skips it and says so in `skipped`), a fact that was not
  given (an e-mail, opening hours, a WhatsApp number) is left out, and a missing required fact raises.
* The styling is `library.css`, written against the G-APPLE design contract (omni_prod/g_apple/contract.py): only
  the contract's tokens, the 8-grid, two weights, one radius. `page()` puts the contract's own :root block first.
* Four art directions (directions.json: formal, warm, bold, elegant), chosen by the business's palette, change the
  hero, the panel, the numbers strip and the cards, never the structure.
* Section tones come from the position on the page (plain and tint alternate, one primary-coloured beat), so any subset
  of sections keeps a rhythm.
* Right-to-left by logical properties; one <h1>; a skip link; native <details> for the menu and the FAQ; a phone action
  bar; the main action (call / WhatsApp) at the top, in the middle and at the end; LocalBusiness structured data from the
  given facts only.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from urllib.parse import quote

from .. import channels as CH
from .. import photo_picker as PP
from .. import logo_picker as LP
from .. import typography as T
from . import hero_video as HV
from . import open_resources as OR

HERE = Path(__file__).resolve().parent
# shipped without its comments: a comment that names what the page avoids must not read as the thing itself
LIBRARY_VERSION = '3'


def _minify(css: str) -> str:
    """Comments out, whitespace collapsed around braces and semicolons only (never inside a selector or a calc()): the
    page must fit the 45,000 characters the truth gate reads (preview_smoke)."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    css = re.sub(r'\s+', ' ', css)
    css = re.sub(r'\s*([{};,>])\s*', r'\1', css)       # never inside calc(): + and - keep their spaces
    css = re.sub(r':\s+', ':', css)                      # "prop: value", "(max-width: 960px)"; a selector has no ": "
    return css.replace(';}', '}').strip()


_LAYER_MARK = re.compile(r'/\*\s*@layer\s+(\w+)\s*\*/')


def layers(css: str) -> tuple[str, str]:
    """(base, design) of a stylesheet that marks its two layers with `/* @layer base */` and `/* @layer design */`
    (text before the first mark is base), each minified, each in the file's own order. The website crew's page developer
    (site_content/page_developer.py) writes the design layer of a page; the base layer -- accessibility, the menu, the forms,
    right-to-left, the structure of every section -- stays the library's. A mark with another name raises."""
    parts, name, at = {'base': [], 'design': []}, 'base', 0
    for m in _LAYER_MARK.finditer(css):
        parts[name].append(css[at:m.start()])
        name, at = m.group(1), m.end()
        if name not in parts:
            raise ValueError(f'library.css names a layer {name!r}; the layers are base and design')
    parts[name].append(css[at:])
    return tuple(_minify(''.join(parts[k])) for k in ('base', 'design'))


_LIBRARY_CSS = (HERE / 'library.css').read_text(encoding='utf-8')
CSS = _minify(_LIBRARY_CSS)
BASE_CSS, DESIGN_CSS = layers(_LIBRARY_CSS)      # the page developer replaces DESIGN_CSS (page(design_css=...)); CSS is both
# classes the page's own script adds at run time (they are in no markup the library writes)
_SCRIPT_CLASSES = frozenset({'is-away'})
_SCRIPT_CLASSES |= {'is-paused'}       # warehouse 137: the video button's paused state (hero_video.SCRIPT)
PURGE = True        # the screenshot test turns it off to compare


def _blocks(css: str) -> list[tuple[str, str]]:
    """Top-level (prelude, body) pairs of minified CSS (no comments; braces only as block delimiters)."""
    out, i = [], 0
    while i < len(css):
        j = css.index('{', i)
        depth, k = 1, j + 1
        while depth:
            depth += {'{': 1, '}': -1}.get(css[k], 0)
            k += 1
        out.append((css[i:j], css[j + 1:k - 1]))
        i = k
    return out


def _selectors(prelude: str) -> list[str]:
    parts, depth, cur = [], 0, ''
    for ch in prelude:
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if ch == ',' and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    return parts + [cur]


def purge(css: str, classes: set, attrs: dict) -> str:
    """The rules this page can use: a selector naming a class no element on the page carries, or a body attribute value
    the page does not have (another art direction), cannot match anything and is left out -- so the page carries only
    its own style and its text stays inside the 45,000 characters the truth gate and the reviewer read. Nothing that
    can match is removed (a screenshot test compares the page with and without purging)."""
    def alive(sel: str) -> bool:
        if any(c not in classes and c not in _SCRIPT_CLASSES for c in re.findall(r'\.([A-Za-z_][\w-]*)', sel)):
            return False
        return all(attrs.get(k) == v for k, v in re.findall(r'\[(data-[\w-]+)="([^"]*)"\]', sel))
    out = []
    for prelude, body in _blocks(css):
        if prelude.startswith('@keyframes'):
            out.append(f'{prelude}{{{body}}}')
        elif prelude.startswith('@'):
            inner = purge(body, classes, attrs)
            if inner:
                out.append(f'{prelude}{{{inner}}}')
        else:
            sels = [x for x in _selectors(prelude) if alive(x)]
            if sels:
                out.append(f'{",".join(sels)}{{{body}}}')
    return ''.join(out)
DIRECTIONS = json.loads((HERE / 'directions.json').read_text(encoding='utf-8'))
NBSP = ' '


def e(s) -> str:
    """The customer's text in a text node: escaped (& < >) but quotes kept as typed (בע"מ, ושות'), and a shekel sign never
    wraps away from its number ("250 ₪")."""
    return html.escape(str(s), quote=False).replace(' ₪', NBSP + '₪')


def ea(s) -> str:
    """The customer's text inside an attribute value: quotes escaped too."""
    return html.escape(str(s), quote=True)


_TIME = re.compile(r'\d{1,2}:\d{2}')


def _val(v) -> str:
    """A fact's value; opening hours are kept whole per day (round 2: "ו׳ 06:30–" / "14:00" at 320px): each
    segment between ' · ', ', ' or '; ' is one unbreakable span."""
    v = str(v)
    if not _TIME.search(v):
        return e(v)
    parts = re.split(r'(\s+·\s+|,\s+|;\s+)', v)
    return ''.join(e(p) if i % 2 else f'<span class="hours-seg">{e(p)}</span>' for i, p in enumerate(parts))


# The library writes its own words (the menu, the form, the footer, the skip link) in Hebrew only: a contract for a
# page of another script is refused here, never rendered with Hebrew around it (warehouse 129).
LIBRARY_SCRIPT = 'hebrew'
LANG_OF_SCRIPT = {LIBRARY_SCRIPT: 'he'}   # the language code of a page by its alphabet (the library writes Hebrew only)


def page_fonts(contract: dict) -> tuple[str, dict | None]:
    """(script, pair or None) of the page a contract describes. A contract that locks a pair (typography.contract_fonts
    through g_apple.contract.build) names one from the library, and its tokens are that pair's; a contract without one
    may name only fonts of the library's script (or generic families). Anything else raises FontNotInLibrary; a pair
    of another script raises UnsupportedScript (warehouses 126, 129)."""
    tokens, locked = contract['tokens'], contract.get('fonts')
    if locked is None:
        for token in ('--font-family', '--font-display'):
            T.check_stack(tokens.get(token, ''), LIBRARY_SCRIPT)
        return LIBRARY_SCRIPT, None
    p = T.pair(locked['pair'])
    if p['script'] != locked['script']:
        raise T.FontNotInLibrary(f"pair {p['id']!r} is a {p['script']} pair, the contract says {locked['script']}")
    if (tokens.get('--font-family'), tokens.get('--font-display')) != (T.stack(p['body']), T.stack(p['display'])):
        raise T.FontNotInLibrary(f"the contract's font tokens are not those of pair {p['id']!r}")
    if p['script'] != LIBRARY_SCRIPT:
        raise T.UnsupportedScript(f"the section library writes its own words in Hebrew only; a {p['script']} page "
                                  'needs its own skeleton (warehouse 129)')
    return p['script'], p


def font_links(contract: dict) -> str:
    """Google Fonts for the contract's body and heading fonts (each loaded once, weights 400 and 700, display=swap);
    a system font stack loads nothing. A contract that locks a pair loads exactly the pair's faces and weights."""
    _, locked = page_fonts(contract)
    if locked is not None:
        return T.font_link(locked)
    names = []
    for token in ('--font-family', '--font-display'):
        m = re.match(r"\s*'([^']+)'", contract['tokens'].get(token, ''))
        if m and m.group(1) not in names:
            names.append(m.group(1))
    if not names:
        return ''
    families = '&'.join('family=' + n.replace(' ', '+') + ('' if n in DIRECTIONS['single_weight_display'] else ':wght@400;700')
                        for n in names)
    return ('<link rel="preconnect" href="https://fonts.googleapis.com">'
            '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
            f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{families}&display=swap">')


def design_contract(palette: str) -> dict:
    """The declared design contract of a palette's categories (warehouse 125): {palette, direction, display,
    font_scale, spacing_rhythm, font_cap, contrast_rules, variants}. `variants` is {'base', 'dark', 'light'}, each
    {primary, accent, background, ink}. A palette the library or the colour data does not know raises."""
    from .. import vertical_palettes as VP
    entry = direction_for(palette)
    contract = DIRECTIONS['contract']
    colours = VP.load()['palettes'][palette]
    return {'palette': palette, 'direction': entry['direction'], 'display': entry['display'],
            'font_scale': dict(contract['directions'][entry['direction']]['font_scale']),
            'spacing_rhythm': dict(contract['spacing_rhythm']), 'font_cap': dict(contract['font_cap']),
            'contrast_rules': dict(contract['contrast']),
            'variants': {'base': {r: colours[r] for r in VP.ROLES}, **VP.variants_for(palette)}}


def direction_for(palette: str) -> dict:
    """{'direction', 'display'} of a vertical palette (vertical_palettes.json). An unknown palette raises."""
    if palette not in DIRECTIONS['palettes']:
        raise KeyError(f'no art direction for palette {palette!r}')
    return DIRECTIONS['palettes'][palette]


ICONS = json.loads((HERE / 'icons.json').read_text(encoding='utf-8'))['icons']
# icon name -> Lucide name (icons.json); 'whatsapp' is a brand mark Lucide does not carry, drawn here as it always was
_LUCIDE = {'phone': 'phone', 'mail': 'mail', 'arrow': 'arrow-left', 'menu': 'menu', 'pin': 'map-pin', 'clock': 'clock',
           'map': 'map', 'check': 'check'}
_WHATSAPP = ('<path d="M3 21l1.6-4.8A8.5 8.5 0 1 1 8 19.6z"/><path d="M9 9.5c.5 2 2 3.5 4 4l1.2-1.2 2 1-.6 1.7c-3.4.4-7-3.2-6.6-6.6'
             'l1.7-.6 1 2z"/>')


def _icon(name: str) -> str:
    """Line icons: Lucide (ISC, icons.json, inlined as SVG -- no icon font, no script) and the WhatsApp mark. Always
    aria-hidden: an icon never carries the meaning, the visible label next to it does. An unknown name raises."""
    if name == 'whatsapp':
        body = _WHATSAPP
    elif name in _LUCIDE:
        body = ''.join('<' + tag + ''.join(f' {k}="{v}"' for k, v in attrs.items()) + '/>' for tag, attrs in ICONS[_LUCIDE[name]])
    else:
        raise KeyError(f'no icon {name!r}; one of {sorted(_LUCIDE) + ["whatsapp"]}')
    return (f'<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true" focusable="false">{body}</svg>')


# The hero panel's drawing, one per direction (no stock photo, no clip-art of the trade). It sits in the panel's top part
# and fades out above the figure. 'columns' is the classical one a law or finance office may ask for by name.
ARTS = {
    'lines': ''.join(f'<path d="M{40 + i * 44} 0v{180 + (i * 67) % 140}"/>' for i in range(11))
             + '<circle cx="372" cy="150" r="118"/><circle cx="372" cy="150" r="70"/>',
    'columns': '<path d="M30 160 260 40l230 120Z"/><path d="M40 168h440"/><circle cx="260" cy="110" r="24"/>'
               + ''.join(f'<rect x="{60 + i * 70}" y="176" width="34" height="320" rx="3"/>' for i in range(6)),
    'arches': ''.join(f'<path d="M{30 + i * 160} 330V170a70 70 0 0 1 140 0v160"/>'
                      f'<path d="M{55 + i * 160} 330V180a45 45 0 0 1 90 0v150"/>' for i in range(3))
              + '<circle cx="505" cy="28" r="44"/>',
    'diagonals': ''.join(f'<path d="M{-200 + i * 70} 360 {160 + i * 70} 0"/>' for i in range(11))
                 + '<path d="M300 0 520 220" stroke-width="18"/>',
}
DEFAULT_ART = {'formal': 'lines', 'warm': 'arches', 'bold': 'diagonals', 'elegant': None}

# Image placements (the owner, 2026-11-30): how the page's pictures sit. Content key `placement`; without it the page is
# what it was before the key existed. The default of each business palette is in directions.json; the customer's own words
# win (`placement_for`).
#   full   the hero picture spans the full width behind the headline
#   fixed  the same, and the picture stays put while the page scrolls over it
#   split  picture and text alternate sides: the about picture opposite the hero panel; gallery rows alternate
#   grid   small uniform thumbnails in a grid (a catalogue)
_PLACEMENT_SPECS = {k: v for k, v in DIRECTIONS['placements'].items() if not k.startswith('_')}
PLACEMENTS = tuple(_PLACEMENT_SPECS)
MOTIONS = ('scroll', 'none')


def placement_for(entry: dict, text: str | None = None) -> str:
    """The placement of a page: the first one the customer's words name (the earliest mention wins; directions.json
    `placements[*].words`), else the palette entry's own `placement` (the vertical's default). An entry with a placement
    the library does not have raises -- never a silent default."""
    t = (text or '').lower()
    hits = sorted((t.index(w.lower()), name) for name, spec in _PLACEMENT_SPECS.items()
                  for w in spec['words'] if w.lower() in t)
    chosen = hits[0][1] if hits else entry.get('placement')
    if chosen not in PLACEMENTS:
        raise ValueError(f'placement {chosen!r} is not one of {PLACEMENTS}')
    return chosen


def _map_data(m: dict) -> dict:
    """The map's facts: lat, lng (decimal degrees), zoom (default 16), label (optional). Anything else raises."""
    extra = set(m) - {'lat', 'lng', 'zoom', 'label'}
    lat, lng, zoom = m.get('lat'), m.get('lng'), m.get('zoom', 16)
    ok = (isinstance(lat, (int, float)) and isinstance(lng, (int, float)) and not isinstance(lat, bool)
          and not isinstance(lng, bool) and -90 <= lat <= 90 and -180 <= lng <= 180 and isinstance(zoom, int) and 1 <= zoom <= 19)
    if extra or not ok:
        raise ValueError(f'map needs lat (-90..90), lng (-180..180) and an optional zoom (1..19), got {m!r}')
    return {'lat': float(lat), 'lng': float(lng), 'zoom': zoom}


def _art(name: str | None) -> str:
    if name is None:
        return ''
    if name not in ARTS:
        raise ValueError(f'unknown hero art {name!r}; one of {sorted(ARTS)} or "none"')
    return ('<svg class="panel-art" viewBox="0 0 520 520" preserveAspectRatio="xMidYMin slice" fill="none" '
            f'stroke="currentColor" stroke-width="2" aria-hidden="true" focusable="false">{ARTS[name]}</svg>')


def img(image: dict, *, eager: bool = False, cls: str = '', decorative: bool = False,
        priority: bool = True) -> str:
    """A customer image: src, alt (required, said, never empty for content), optional width/height. The first screen's
    image loads eagerly with high priority; every other image is lazy (perf gates)."""
    if not image.get('alt') and not decorative:
        raise ValueError(f"an image without alt text: {image.get('src')!r}")
    alt = '' if decorative else image['alt']      # decorative: the business name is written next to it (header brand)
    size = ''.join(f' {k}="{int(image[k])}"' for k in ('width', 'height') if image.get(k))
    load = (' loading="eager"' + (' fetchpriority="high"' if priority else '')) if eager else ' loading="lazy"'
    klass = f' class="{ea(cls)}"' if cls else ''
    hidden = ' aria-hidden="true"' if decorative else ''      # alt="" is accepted by the a11y gate only when marked so
    return f'<img{klass} src="{ea(image["src"])}" alt="{ea(alt)}"{hidden}{size}{load} decoding="async">'


def tel(phone: str) -> str:
    digits = ''.join(c for c in phone if c.isdigit() or c == '+')
    return 'tel:' + digits


def wa(phone: str, text: str = '') -> str:
    digits = ''.join(c for c in phone if c.isdigit())
    if digits.startswith('0'):
        digits = '972' + digits[1:]
    return f'https://wa.me/{digits}' + (f'?text={quote(text)}' if text else '')


def _call(c: dict, label: str | None = None, cls: str = 'btn btn-primary') -> str:
    return f'<a class="{cls}" href="{tel(c["phone"])}">{_icon("phone")}<span>{e(label or c["phone"])}</span></a>'


def _whatsapp(c: dict, cls: str = 'btn btn-secondary') -> str:
    return f'<a class="{cls}" href="{wa(c["whatsapp"])}">{_icon("whatsapp")}<span>וואטסאפ</span></a>' if c.get('whatsapp') else ''


def _need(d: dict, keys: tuple, where: str) -> None:
    missing = [k for k in keys if not d.get(k)]
    if missing:
        raise ValueError(f'{where}: missing {missing} (a section is given in full or left out; nothing is filled in)')


CRUMBS_LABEL = 'מיקום באתר'
_TITLE_TAG = re.compile(r'<h2 class="title" id="[^"]+">.*?</h2>', re.S)


def _title(d: dict, key: str) -> str:
    """A section's own title, exactly as its head writes it (read back from the head, so the tag is written once)."""
    m = _TITLE_TAG.search(_head({k: v for k, v in d.items() if k != '_page'}, key))
    if m is None:
        raise ValueError(f'section {key!r} has a head without its title')
    return m.group(0)


def _head(d: dict, key: str) -> str:
    _need(d, ('title',), key)
    eyebrow = f'<p class="eyebrow">{e(d["eyebrow"])}</p>' if d.get('eyebrow') else ''
    lead = f'<p class="lead">{e(d["lead"])}</p>' if d.get('lead') else ''
    pg = d.get('_page')
    if pg:
        # the section that opens a page of a multi-page site (site_plan.py): under a breadcrumb back to the home page,
        # the page's name is its one h1 (in the eyebrow's place: the name of the page, as the menu says it) and the
        # section's own title stays the h2 it is, so the headings below it keep their order (h1, h2, h3)
        crumbs = (f'<nav class="crumbs" aria-label="{CRUMBS_LABEL}"><a href="{ea(pg["home"])}">{e(pg["home_label"])}</a>'
                  f'<span aria-hidden="true">/</span><span aria-current="page">{e(pg["label"])}</span></nav>')
        return (f'<div class="section-head section-head--page">{crumbs}<h1 class="page-name">{e(pg["label"])}</h1>'
                + _title(d, key) + f'{lead}</div>')
    return f'<div class="section-head">{eyebrow}<h2 class="title" id="{key}-title">{e(d["title"])}</h2>{lead}</div>'


def _section(key: str, tone: str, inner: str, wrap: str = '') -> str:
    cls = ' '.join(['section'] + tone.split())
    return (f'<section class="{cls}" id="{key}" aria-labelledby="{key}-title"><div class="wrap{" " + wrap if wrap else ""}">'
            f'{inner}</div></section>')


_LONG_NAV = 48          # characters of link text: more than this does not fit beside the brand on a laptop


CURRENT = ' class="is-current" aria-current="page"'


def site_links(site: dict) -> str:
    """The page links of a multi-page site, in the menu's order; the page being rendered is marked (aria-current and a
    class the style reads). The same links in the header, the phone's sheet menu and the footer."""
    return ''.join(f'<a href="{ea(p["file"])}"{CURRENT if p["id"] == site["current"] else ""}>{e(p["label"])}</a>'
                   for p in site['pages'])


def _to(c: dict, key: str) -> str:
    """Where a section is: on this page (`#key`), or on its own page of a multi-page site."""
    return (c.get('_site_href') or {}).get(key) or f'#{key}'


def header(c: dict, rendered: list[str], site: dict | None = None) -> str:
    items = [(i, t) for i, t in c.get('nav', ()) if i in rendered]       # never a link to a section that was left out
    links = ''.join(f'<a href="#{ea(i)}">{e(t)}</a>' for i, t in items)
    top = '#top'
    if site is not None:
        # a multi-page site: the menu is the site's pages, and the brand leads home from every other page
        items = [(p['file'], p['label']) for p in site['pages']]
        links = site_links(site)
        top = '#top' if site.get('head') is None else site['pages'][0]['file']
    long = len(items) > 5 or sum(len(t) for _, t in items) > _LONG_NAV
    tagline = f'<span>{e(c["tagline"])}</span>' if c.get('tagline') else ''
    if c.get('brand_kit'):      # the generated logo kit (logo_picker): the lockup image is the brand; the name stays in the text
        tagline += f'<img class="brand-logo" src="{LP.marker("logo")}" alt="" aria-hidden="true" height="48" decoding="async">'
    nav = f'<nav class="nav" aria-label="ניווט ראשי">{links}</nav>' if items else ''
    menu = (f'<details class="menu{" menu--sheet" if site is not None else ""}"><summary aria-label="ניווט באתר">{_icon("menu")}</summary>'
            f'<nav id="site-menu" aria-label="ניווט ראשי בטלפון">{links}</nav></details>'
            if items else '')
    logo = c.get('brand_image')      # the brand slot: an uploaded logo or a generated icon, before the name
    if logo:
        brand = (f'<a class="brand brand--logo" href="{top}">{img(logo, eager=True, cls="brand-logo", decorative=not logo.get('alt'),
                                 priority=False)}'
                 f'<span class="brand-text"><b>{e(c["name"])}</b>{tagline}</span></a>')
    else:
        brand = f'<a class="brand" href="{top}"><b>{e(c["name"])}</b>{tagline}</a>'
    return (f'<header class="site-header{" site-header--long" if long else ""}"><div class="wrap">'
            f'{brand}{nav}'
            f'<div class="header-actions">{_call(c, cls="btn btn-primary header-call")}{menu}</div></div></header>')


def has_panel(c: dict) -> bool:
    h = c['hero']
    return bool(h.get('image') or h.get('panel_figure') or h.get('panel_facts'))


def hero(c: dict, tone: str, direction: str, merge_stats: bool = False) -> str:
    h = c['hero']
    _need(h, ('title', 'lead', 'cta'), 'hero')
    primary_href = _to(c, 'contact') if c.get('contact') else tel(c['phone'])
    second = _whatsapp(c) or (_call(c, cls='btn btn-secondary') if c.get('contact') else '')
    eyebrow = f'<p class="eyebrow">{e(h["eyebrow"])}</p>' if h.get('eyebrow') else ''
    note = f'<p class="hero-note">{e(h["note"])}</p>' if h.get('note') else ''
    copy = (f'<div class="hero-copy">{eyebrow}<h1 id="hero-title">{e(h["title"])}</h1><p class="lead">{e(h["lead"])}</p>'
            f'<div class="actions"><a class="btn btn-primary" href="{primary_href}">{e(h["cta"])}</a>{second}</div>{note}</div>')
    if not has_panel(c):
        return (f'<section class="hero hero--solo" id="top" aria-labelledby="hero-title"><div class="wrap">{copy}</div>'
                f'</section>')
    facts = ''.join(f'<div><dt>{e(f[0])}</dt><dd>' + (f'<a href="{ea(f[2])}">{e(f[1])}</a>' if len(f) > 2 else _val(f[1]))
                    + '</dd></div>' for f in h.get('panel_facts', ()))
    art = h.get('art', DEFAULT_ART[direction])
    visual = img(h['image'], eager=not c.get('brand_image'), cls='panel-photo') if h.get('image') else _art(None if art == 'none' else art)
    figure = (f'<p class="panel-figure">{e(h["panel_figure"])}</p><p class="panel-caption">{e(h.get("panel_caption", ""))}</p>'
              if h.get('panel_figure') else '')
    if merge_stats:
        # elegant (round 2): the panel figure and the numbers strip are one row in the first screen, not two bands
        row = ([(h['panel_figure'], h.get('panel_caption', ''))] if h.get('panel_figure') else []) + stats_shown(c)
        figure = '<dl class="panel-stats">' + ''.join(f'<div><dt>{e(k)}</dt><dd{_count(c, v)}>{e(v)}</dd></div>' for v, k in row) + '</dl>'
    if h.get('video'):          # warehouse 137: page() checked the video and computed the card's opacity (_scrim)
        return _hero_video(c, h, copy, facts, figure)
    if c.get('placement') in ('full', 'fixed') and h.get('image'):
        return _hero_full(c, h, copy, facts, figure, fixed=c['placement'] == 'fixed')
    banner = ' hero--banner' if _layout(c, 'hero') == 'banner' else ''
    return (f'<section class="hero{banner}" id="top" aria-labelledby="hero-title"><div class="wrap">{copy}'
            f'<div class="panel{" panel--photo" if h.get("image") else ""}" role="group" '
            f'aria-label="{ea(h.get("panel_label") or c["name"])}">{"" if h.get("image") else visual}{figure}'
            f'{f"<dl>{facts}</dl>" if facts else ""}{visual if h.get("image") else ""}</div></div></section>')


def _hero_full(c: dict, h: dict, copy: str, facts: str, figure: str, *, fixed: bool) -> str:
    """The hero with its picture across the full width behind the headline (placement full), and kept in place while the
    page scrolls over it (placement fixed: the picture is fixed inside a clipped box, which works on phones too). The
    colour over the picture is the primary at 92%, the text its contrast colour: the contract's own pair."""
    parallax = ' data-parallax' if c.get('motion') == 'scroll' and not fixed else ''
    pic = img(h['image'], eager=True, cls='hero-img').replace('<img ', f'<img{parallax} ', 1)
    bg = f'<div class="hero-bg{" hero-bg--fixed" if fixed else ""}">{pic}</div>'
    panel = (f'<div class="panel panel--facts" role="group" aria-label="{ea(h.get("panel_label") or c["name"])}">{figure}'
             f'{f"<dl>{facts}</dl>" if facts else ""}</div>') if (figure or facts) else ''
    solo = '' if panel else ' hero--solo'
    return (f'<section class="hero hero--full{" hero--fixed" if fixed else ""}{solo}" id="top" aria-labelledby="hero-title">'
            f'{bg}<div class="wrap">{copy}{panel}</div></section>')


def _hero_video(c: dict, h: dict, copy: str, facts: str, figure: str) -> str:
    """The hero with the site's own short video behind the headline (warehouse 137, hero_video.py): the hero picture is
    the poster (all a phone, Save-Data or reduced motion ever gets), the words sit on a card of the page colour at the
    opacity `scrim` computed for this contract, and a pause/play button sits at the hero's inline end."""
    bg, button = HV.markup(h['video'], h['image'], c['_lang'], ea, phones=bool(h.get('video_phones')), portrait=h.get('video_portrait'))   # video_phones: site_video.py (OMNI_SITE_VIDEO=owner)
    scrim = f'<span class="hero-scrim" style="opacity:{int(c["_scrim"]) / 100:.2f}" aria-hidden="true"></span>'
    card = copy.replace('<div class="hero-copy">', '<div class="hero-copy">' + scrim, 1)
    if card == copy:
        raise ValueError('the hero copy no longer opens with <div class="hero-copy">: the scrim has nowhere to go')
    pic = img(h['image'], eager=True, cls='hero-img')
    panel = (f'<div class="panel panel--facts" role="group" aria-label="{ea(h.get("panel_label") or c["name"])}">{figure}'
             f'{f"<dl>{facts}</dl>" if facts else ""}</div>') if (figure or facts) else ''
    solo = '' if panel else ' hero--solo'
    return (f'<section class="hero hero--full hero--video{solo}" id="top" aria-labelledby="hero-title">'
            f'<div class="hero-bg">{pic}{bg}</div>'
            f'<div class="wrap">{card}{panel}</div>{button}</section>')


def stats_shown(c: dict) -> list:
    """The strip's numbers less the one the hero panel already shows (a number is said once in the top half)."""
    figure = c['hero'].get('panel_figure')
    return [(v, label) for v, label in c.get('stats') or () if v != figure]


def _count(c: dict, value: str) -> str:
    """The motion pack's counter marker on a numbers-strip value (site_motion.count_attr); '' for every build without the pack."""
    if not c.get('motion_pack'):
        return ''
    from .. import site_motion as SM
    return SM.count_attr(value)


def stats(c: dict, tone: str) -> str:
    items = ''.join(f'<div class="stat"><dt>{e(label)}</dt><dd{_count(c, value)}>{e(value)}</dd></div>' for value, label in stats_shown(c))
    label = c.get('stats_label') or f'{c["name"]} במספרים'
    return f'<section class="stats" aria-label="{ea(label)}"><div class="wrap"><dl>{items}</dl></div></section>'


def _layout(c: dict, axis: str) -> str:
    return c['_layout'][axis] if '_layout' in c else LAYOUTS[axis][0]


def item_figure(images, n: int) -> str:
    """The picture of the n-th item of a services or process list (item_images, parallel to the items; None for an item with none)."""
    image = images[n] if images and n < len(images) else None
    return f'<figure class="item-img">{img(image)}</figure>' if image else ''


def services(c: dict, tone: str) -> str:
    s = c['services']
    pics = s.get('item_images')
    if _layout(c, 'services') == 'list':           # an editorial numbered list: rows on hairlines, no boxes
        rows = ''.join(f'<li>{item_figure(pics, n)}<h3>{e(t)}</h3><p>{e(d)}</p></li>' for n, (t, d) in enumerate(s['items']))
        return _section('services', tone, f'{_head(s, "services")}<ol class="svc-list">{rows}</ol>')
    cards = ''.join(f'<article class="card">{item_figure(pics, n)}<h3>{e(t)}</h3><p>{e(d)}</p></article>' for n, (t, d) in enumerate(s['items']))
    return _section('services', tone, f'{_head(s, "services")}<div class="cards">{cards}</div>')


def _norm(v) -> str:
    """A value as a reader compares it: whitespace collapsed; digits only when digits make up half of it."""
    v = ' '.join(str(v).split())
    digits = re.sub(r'\D', '', v)
    return digits if digits and 2 * len(digits) >= len(re.sub(r'\s', '', v)) else v


def _runs(v) -> set:
    return {r.replace(',', '') for r in re.findall(r'\d[\d,]{2,}', str(v))}


def about_facts(c: dict, rendered: list[str]) -> tuple[list, list]:
    """(kept, dropped labels): an about fact the page already said -- the hero panel's figure and facts, the numbers
    strip when it is shown -- is not said again (round 2: the café's "2014" three times, its address four)."""
    h, said = c['hero'], []
    if h.get('panel_figure'):
        said += [h['panel_figure'], f"{h['panel_figure']} {h.get('panel_caption', '')}"]
    said += [f[1] for f in h.get('panel_facts', ())]
    if 'stats' in rendered or 'stats' in c.get('_merged', ()):
        said += [x for v, label in stats_shown(c) for x in (v, f'{v} {label}')]
    norms, runs = {_norm(x) for x in said}, set().union(set(), *(_runs(x) for x in said))
    kept, dropped = [], []
    for k, v in c['about'].get('facts') or ():
        same = _norm(v) in norms or _norm(str(v).split(',')[0]) in norms or bool(_runs(v) & runs)
        (dropped.append(k) if same else kept.append((k, v)))
    return kept, dropped


def about(c: dict, tone: str, facts: list | None = None) -> str:
    a = c['about']
    facts = a.get('facts') or [] if facts is None else facts
    paras = ''.join(f'<p>{e(p)}</p>' for p in a.get('paragraphs', ()))
    side = (f'<figure class="about-photo">{img(a["image"])}</figure>' if a.get('image') else
            f'<dl class="facts">{"".join(f"<div><dt>{e(k)}</dt><dd>{_val(v)}</dd></div>" for k, v in facts)}</dl>'
            if facts else '')
    return _section('about', tone, f'<div>{_head(a, "about")}{paras}</div>{side}', 'split')


_TITLES = {'ד״ר', 'ד"ר', 'דר׳', 'עו״ד', 'עו"ד', 'פרופ׳', "פרופ'", 'רו״ח', 'רו"ח', 'מר', 'גב׳', 'הרב', 'Dr.', 'Dr', 'Prof.'}


def initials(name: str) -> str:
    """Two letters for a member without a photo; a title ('ד״ר', 'עו״ד') is not part of a name."""
    words = [w for w in name.split() if w not in _TITLES] or name.split()
    return ''.join(w[0] for w in words[:2])


def team(c: dict, tone: str) -> str:
    t = c['team']

    def member(m):
        face = img(m['photo'], cls='member-photo') if m.get('photo') else \
            f'<span class="member-initials" aria-hidden="true">{e(initials(m["name"]))}</span>'
        # the heading comes first in the markup (a row of three never opens with an image); CSS puts the face beside it
        return f'<article class="member"><h3>{e(m["name"])}</h3><p>{e(m["role"])}</p>{face}</article>'
    return _section('team', tone, f'{_head(t, "team")}<div class="members">{"".join(member(m) for m in t["members"])}</div>')


def testimonials(c: dict, tone: str) -> str:
    """Only the customer's own testimonials, each with the name the customer gave; none given -> not rendered."""
    t = c['testimonials']
    quotes = ''.join(f'<figure class="quote"><blockquote><p>{e(q["text"])}</p></blockquote>'
                     f'<figcaption>{e(q["name"])}</figcaption></figure>' for q in t['items'])
    feature = ' quotes--feature' if _layout(c, 'testimonials') == 'feature' and len(t['items']) > 1 else ''
    return _section('testimonials', tone, f'{_head(t, "testimonials")}<div class="quotes{feature}">{quotes}</div>')


def pricelist(c: dict, tone: str) -> str:
    """A menu or price list -- only the items and prices the customer gave. Groups (e.g. "שתייה חמה") are optional;
    an item without a price shows none (never a guessed price)."""
    p = c['pricelist']

    def row(i):
        price = f'<span class="price">{e(i["price"])}</span>' if i.get('price') else ''
        desc = f'<p>{e(i["desc"])}</p>' if i.get('desc') else ''
        fig = item_figure([i.get('image')], 0)          # a dish with a picture (the owner's account): the picture first, the name and the price beside it
        return f'<li>{fig}<div class="item-head"><h4>{e(i["name"])}</h4>{price}</div>{desc}</li>'
    if c.get('menu_accordion') and len(p['groups']) >= 2:      # the owner's account (2026-12-25): each group folds, the first open; no script, every item stays in the page; one group is not folded
        groups = ''.join(f'<details class="price-group price-group--fold"{" open" if n == 0 else ""}><summary><h3>{e(g["title"])}</h3></summary>'
                         f'<ul class="items">{"".join(row(i) for i in g["items"])}</ul></details>' for n, g in enumerate(p['groups']))
    else:       # one group on the owner's account: not folded, its dishes still cards from 900 px (the review of #999: one full-width row per dish)
        cls = 'price-group price-group--cards' if c.get('menu_accordion') else 'price-group'
        groups = ''.join(f'<div class="{cls}"><h3>{e(g["title"])}</h3><ul class="items">'
                         f'{"".join(row(i) for i in g["items"])}</ul></div>' for g in p['groups'])
    return _section('pricelist', tone, f'{_head(p, "pricelist")}<div class="price-groups">{groups}</div>')


def gallery(c: dict, tone: str) -> str:
    """The customer's own photos of their work; captions only when given."""
    g = c['gallery']
    figs = ''.join(f'<figure>{img(i)}' + (f'<figcaption>{e(i["caption"])}</figcaption>' if i.get('caption') else '')
                   + '</figure>' for i in g['images'])
    kind = {'grid': ' gallery--thumbs', 'split': ' gallery--rows'}.get(c.get('placement'), '')
    return _section('gallery', tone, f'{_head(g, "gallery")}<div class="gallery{kind}">{figs}</div>')


def process(c: dict, tone: str) -> str:
    p = c['process']
    pics = p.get('item_images')
    steps = ''.join(f'<li>{item_figure(pics, n)}<h3>{e(t)}</h3><p>{e(d)}</p></li>' for n, (t, d) in enumerate(p['steps']))
    if _layout(c, 'process') == 'timeline':       # a vertical rail beside the heading
        return _section('process', tone, f'{_head(p, "process")}<ol class="steps steps--timeline">{steps}</ol>', 'aside-layout')
    return _section('process', tone, f'{_head(p, "process")}<ol class="steps">{steps}</ol>')


def faq(c: dict, tone: str) -> str:
    f = c['faq']
    items = ''.join(f'<details><summary>{e(q)}</summary><div><p>{e(a)}</p></div></details>' for q, a in f['items'])
    if _layout(c, 'faq') == 'stacked':             # the heading above one full-width column of questions
        return _section('faq', tone, f'{_head(f, "faq")}<div class="faq faq--stacked">{items}</div>')
    return _section('faq', tone, f'{_head(f, "faq")}<div class="faq">{items}</div>', 'faq-layout')


def cta(c: dict, tone: str) -> str:
    b = c['cta']
    _need(b, ('title',), 'cta')
    text = f'<p>{e(b["text"])}</p>' if b.get('text') else ''
    return _section('cta', tone, f'<div class="band"><div><h2 id="cta-title">{e(b["title"])}</h2>{text}</div>'
                                 f'<div class="actions">{_call(c)}{_whatsapp(c)}</div></div>')


FORM_NOTE = 'השליחה פותחת את וואטסאפ עם ההודעה מוכנה. היא נשלחת רק כשתלחצו שם על שליחה, ולא נשמרת באתר.'


# a Lucide icon before the label of a contact row; the visible label stays (the icon is aria-hidden and carries nothing)
_ROW_ICON = {'טלפון': 'phone', 'וואטסאפ': 'whatsapp', 'דוא״ל': 'mail', 'כתובת': 'pin', 'שעות פעילות': 'clock'}


def _label(text: str) -> str:
    icon = _ROW_ICON.get(re.sub(r'<[^>]+>', '', text).split(' · ')[0])
    return f'{_icon(icon)}<span>{text}</span>' if icon else text


MAP_ATTRIBUTION = 'המפה: © תורמי OpenStreetMap, ברישיון ODbL'


def _map(c: dict) -> str:
    """A location map (Leaflet + OpenStreetMap), from a lat/lng the customer's page was given -- never looked up here.
    Nothing loads until the visitor presses the button (no tile request on page load, the OSM policy's low volume);
    without JavaScript the link opens openstreetmap.org. The attribution is visible before and after the map opens."""
    m = _map_data(c['map'])
    lat, lng, zoom = m['lat'], m['lng'], m['zoom']
    osm = f'https://www.openstreetmap.org/?mlat={lat}&amp;mlon={lng}#map={zoom}/{lat}/{lng}'
    return (f'<div class="map" data-lat="{lat}" data-lng="{lng}" data-zoom="{zoom}" data-assets="{OR.HREF}">'
            f'<button class="btn btn-secondary map-load" type="button" hidden>{_icon("pin")}<span>הצגת המפה</span></button>'
            f'<div class="map-canvas" role="region" aria-label="מפה: {ea(c["name"])}" hidden></div>'
            f'<p class="map-note"><a href="{osm}">פתיחה ב-OpenStreetMap</a> · {MAP_ATTRIBUTION} '
            f'(<a href="https://www.openstreetmap.org/copyright">זכויות יוצרים</a>)</p></div>')


def _phone_label(p: dict) -> str:
    """The row's label: the customer's own words for the number; a number with none is plainly a phone (or WhatsApp)."""
    words = ' · '.join(p.get('roles') or ())
    if p.get('fax'):
        return e('פקס' + (' · ' + words if words else ''))
    return e(words or ('וואטסאפ' if p.get('whatsapp') and not p.get('as_phone') else 'טלפון'))


def _phone_cell(p: dict) -> str:
    number = f'<bdi dir="ltr">{e(p["span"])}</bdi>'
    cell = f'<a href="{tel(p.get("tel") or p["span"])}">{number}</a>'      # G11 links_tel: every number the page shows can be tapped
    if p.get('whatsapp') and not p.get('fax'):
        cell += f' · <a href="{ea(wa(p["span"]))}">שליחת הודעה בוואטסאפ</a>'
    return cell


def contact(c: dict, tone: str) -> str:
    k = c['contact']
    rows = [('טלפון', f'<a href="{tel(c["phone"])}">{e(c["phone"])}</a>')]
    if c.get('phones'):
        # route stage 1 (2026-11-28): every phone the customer gave, main first, each with the customer's own words for
        # it (never a role of ours); the number is isolated (<bdi dir="ltr">) so RTL text never reorders its digits
        rows = [(_phone_label(p), _phone_cell(p), 'phone-row') for p in c['phones']]
    elif c.get('whatsapp') and c['whatsapp'] != c['phone']:
        # a WhatsApp number of its own is a fact the customer gave: shown as written, not only behind a button; a phone
        # the page shows can be dialled (G11 links_tel)
        rows.append(('וואטסאפ', f'<a href="{tel(c["whatsapp"])}">{e(c["whatsapp"])}</a> · '
                                f'<a href="{ea(wa(c["whatsapp"]))}">שליחת הודעה</a>'))
    if c.get('email'):
        rows.append(('דוא״ל', f'<a href="mailto:{ea(c["email"])}">{e(c["email"])}</a>'))
    ui = c.get('channel_ui')     # warehouse 155: the channels as icons (content key set by the content route, flag on)
    if c.get('address') and ui is not None:
        # the navigation links are channels with icons (omni_prod/channels.py): Waze, Google Maps, Apple Maps, except the
        # ones the customer gave their own link for (those are in their channel list below)
        rows.append(('כתובת', e(c['address']) + CH.navigation(c['address'], lang=ui['lang'],
                                                                 skip=[i['id'] for i in ui['items']])))
    elif c.get('address'):
        q = quote(c['address'])
        rows.append(('כתובת', e(c['address']) + f'<span class="directions">ניווט: <a href="https://waze.com/ul?q={q}">Waze</a>'
                     f' · <a href="https://www.google.com/maps/search/?api=1&amp;query={q}">Google Maps</a></span>'))
    if c.get('hours'):
        rows.append(('שעות פעילות', _val(c['hours'])))
    if ui is not None and ui['items']:
        rows.append(('ערוצים ורשתות', CH.render(ui['items'], lang=ui['lang'], layout='list')))
    info = ''.join(f'<div{(" class=" + chr(34) + r[2] + chr(34)) if len(r) > 2 else ""}><dt>{_label(r[0])}</dt><dd>{r[1]}</dd></div>'
                   for r in rows)
    form = ''
    if c.get('whatsapp'):                       # the form hands the message to WhatsApp; no number -> no form
        req = ' <span class="req">(חובה)</span>'
        topics = (f'<div class="field"><label for="f-topic">נושא הפנייה{req}</label><select id="f-topic" name="topic" required>'
                  '<option value="" disabled selected>בחרו נושא</option>'
                  + ''.join(f'<option>{e(t)}</option>' for t in k['topics']) + '</select></div>') if k.get('topics') else ''
        form = (f'<form class="form" action="{ea(wa(c["whatsapp"]))}" method="get" data-wa="{ea(wa(c["whatsapp"]))}" '
                f'aria-label="טופס יצירת קשר">'
                f'<div class="field"><label for="f-name">שם מלא{req}</label><input id="f-name" name="name" autocomplete="name" required></div>'
                f'<div class="field"><label for="f-phone">טלפון{req}</label><input id="f-phone" name="phone" type="tel" '
                f'autocomplete="tel" inputmode="tel" required></div>{topics}'
                f'<div class="field"><label for="f-message">כמה מילים על הפנייה</label><textarea id="f-message" name="message" rows="3">'
                f'</textarea></div>'
                f'<button class="btn btn-primary" type="submit">{_icon("whatsapp")}<span>{e(k.get("submit") or "המשך בוואטסאפ")}</span></button>'
                f'<p class="form-note">{e(k.get("note") or FORM_NOTE)}</p></form>')
    where = _map(c) if c.get('map') else ''
    return _section('contact', tone, f'<div>{_head(k, "contact")}<dl class="contact-list">{info}</dl>{where}</div>{form}', 'contact')


LEGAL_LINK_TEXT = 'מידע משפטי ופרטיות'


def _legal_link(c: dict) -> str:
    """The footer's link to the legal page (warehouse 127, acceptance 6): only when the content names one -- a page
    without a legal page is byte-identical to what it was before."""
    return f' · <a href="{ea(c["legal_href"])}">{LEGAL_LINK_TEXT}</a>' if c.get('legal_href') else ''


def footer(c: dict, rendered: list[str], site: dict | None = None) -> str:
    links = ''.join(f'<a href="#{ea(i)}">{e(t)}</a>' for i, t in c.get('nav', ()) if i in rendered)
    if site is not None:
        links = site_links(site)
    nav = f'<nav aria-label="ניווט בתחתית העמוד">{links}</nav>' if links else ''
    reach = [f'<a href="{tel(c["phone"])}">{e(c["phone"])}</a>']
    if c.get('email'):
        reach.append(f'<a href="mailto:{ea(c["email"])}">{e(c["email"])}</a>')
    if c.get('whatsapp'):
        reach.append(f'<a href="{ea(wa(c["whatsapp"]))}">וואטסאפ</a>')
    if c.get('address'):
        reach.append(e(c['address']))
    if c.get('hours'):
        reach.append(_val(c['hours']))
    tagline = f'<p>{e(c["tagline"])}</p>' if c.get('tagline') else ''
    year = f'{e(c["year"])} ' if c.get('year') else ''
    ui = c.get('channel_ui')                                  # warehouse 155: the icon row under the contact details
    icons = (f'<div class="channels-block">{CH.render(ui["items"], lang=ui["lang"], layout="row")}</div>'
             if ui is not None and ui['items'] else '')
    credit = ''.join(f'<p class="photo-credit">{PP.credit_html(p)}</p>' for p in c.get('photo_credits') or ())
    return (f'<footer class="site-footer"><div class="wrap"><div><b>{e(c["name"])}</b>{tagline}</div>{nav}'
            f'<div><b>יצירת קשר</b>{"".join(f"<p>{r}</p>" for r in reach)}{icons}</div>'
            f'{credit}<p class="legal">© {year}{e(c["name"])}{_legal_link(c)}</p></div></footer>')


# ---- in-page windows (omni_prod/window_catalog.py) the library renders itself, deterministically ---------------------
# The owner's decision (DECISIONS.md question 14 (b), 2026-11-22): a content site whose customer approved only windows
# listed here takes the library; any other approved window sends the build to the legacy path, by name
# (site_content.decide). A window id passed to page() that is not listed here raises.
RENDERED_WINDOWS = frozenset({'cookie_banner'})
COOKIE_KEY = '148-cookie-consent'       # sessionStorage: the visitor's answer ('accept' / 'necessary') for this visit
COOKIE_TEXT = 'האתר עשוי להשתמש בעוגיות. בחרו אם לאשר את כולן או רק את ההכרחיות לפעולתו.'


def cookie_banner() -> str:
    """The cookie banner of window_catalog's spec, with its script. It is IN THE PAGE FLOW, above the header, never
    fixed: a bar fixed to the bottom of a 390x844 phone covered the hero panel's phone link of the owner's law-firm
    brief (y 818-838), which the production visual check (visual_qa, rule 'overlap', enforced) fails. In the flow it
    covers nothing -- not the main call to action, not the phone action bar -- and pushes the first screen down by its
    own height (under a quarter of a phone screen). Hidden in the markup; its script, right after it, shows it before
    the rest of the page is parsed unless this visit already answered (sessionStorage; a storage the browser refuses
    shows it again, never throws). "אישור" stores 'accept', "רק הכרחי" and the close button store 'necessary'.
    The script reads each answer through `dataset` and never spells the close attribute: the window probe looks for
    that attribute near the root, so only the controls themselves can satisfy it."""
    close = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
             'aria-hidden="true" focusable="false"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg>')
    return (f'<div class="cookie-banner" id="cookie-banner" data-148-window="cookie_banner" role="region" '
            f'aria-label="הודעת עוגיות" hidden><div class="wrap">'
            f'<p class="cookie-text">{e(COOKIE_TEXT)}</p>'
            f'<div class="cookie-actions">'
            f'<button type="button" class="btn btn-primary" data-148-close="accept">אישור</button>'
            f'<button type="button" class="btn btn-secondary" data-148-close="necessary">רק הכרחי</button></div>'
            f'<button type="button" class="cookie-close" data-148-close="necessary" aria-label="סגירת ההודעה">{close}'
            f'</button></div></div>'
            f'<script>(function(){{var b=document.getElementById("cookie-banner"),k="{COOKIE_KEY}",a=null;'
            f'try{{a=sessionStorage.getItem(k);}}catch(x){{}}if(!a)b.hidden=false;'
            f'b.querySelectorAll("button").forEach(function(c){{c.addEventListener("click",function(){{'
            f'try{{sessionStorage.setItem(k,c.dataset["148Close"]);}}catch(x){{}}b.hidden=true;}});}});'
            f'}})();</script>')


WINDOW_RENDERERS = {'cookie_banner': cookie_banner}


def windows_markup(windows) -> str:
    """The markup of the approved windows, in the order given. A window the library does not render, or one named
    twice, raises: the route never sends one here (site_content.decide), and nothing is dropped silently."""
    windows = list(windows or ())
    unknown = sorted(w for w in windows if w not in RENDERED_WINDOWS)
    if unknown or len(set(windows)) != len(windows):
        raise ValueError(f'windows {windows!r}: the library renders only {sorted(RENDERED_WINDOWS)}, each once '
                         f'(not rendered: {unknown})')
    missing = RENDERED_WINDOWS - set(WINDOW_RENDERERS)
    if missing:
        raise KeyError(f'RENDERED_WINDOWS names windows with no renderer: {sorted(missing)}')
    return ''.join(WINDOW_RENDERERS[w]() for w in windows)


def mobile_bar(c: dict) -> str:
    # away while the first screen (which carries the same actions) is on screen: the production visual check reads a
    # fixed bar over the hero's own links as an overlap (the content route's real chain, 2026-11-21)
    return (f'<nav class="mobile-bar is-away" aria-label="פעולות מהירות">{_call(c, "התקשרו")}{_whatsapp(c)}</nav>')


# the form opens WhatsApp with the message ready; the phone action bar steps aside while the page's own call-to-action band
# or the form is on screen, and until the visitor has scrolled past the first screen (read from the scroll position, so a
# full-page screenshot never flips it). The menu's drawer is vendor/menu.js (2026-12-04: it was inline here)
SCRIPT = ('<script>document.querySelectorAll("form[data-wa]").forEach(function(f){f.addEventListener("submit",function(ev){'
          'ev.preventDefault();var d=new FormData(f),t="שלום, שמי "+d.get("name")+". טלפון: "+d.get("phone")'
          '+(d.get("topic")?". נושא: "+d.get("topic"):"")+(d.get("message")?". "+d.get("message"):"");'
          'window.location.href=f.dataset.wa+"?text="+encodeURIComponent(t);});});'
          'var bar=document.querySelector(".mobile-bar"),hero=document.getElementById("top");'
          'if(bar&&"IntersectionObserver" in window){var on=new Set();'
          'var show=function(){bar.classList.toggle("is-away",on.size>0||!!hero&&window.scrollY<hero.offsetHeight);};'
          'var io=new IntersectionObserver(function(es){es.forEach(function(x){if(x.isIntersecting)on.add(x.target);'
          'else on.delete(x.target);});show();});'
          'document.querySelectorAll(".band, #contact form").forEach(function(t){io.observe(t);});'
          'window.addEventListener("scroll",show,{passive:true});}'
          'else if(bar){bar.classList.remove("is-away");}</script>')

# The direction sketch (S6.3): a section that is only outlined -- its real heading and its real background tone, with
# skeleton lines where the words will be -- and the ribbon that says the page is a draft. Used only by page(draft=...).
DRAFT_RIBBON = 'סקיצה · טיוטה — לא האתר הסופי'


def is_outline(value) -> bool:
    return isinstance(value, dict) and value.get('outline') is True


def outline_block(key: str, tone: str, d: dict) -> str:
    """An outlined section: the heading it will have and skeleton lines in place of its text (never invented words)."""
    _need(d, ('title',), key)
    return _section(key, tone, f'{_head(d, key)}<div class="skeleton" aria-hidden="true"><i></i><i></i><i></i></div>')


# order on the page; a section whose key is missing from the content is skipped, never filled with invention. The
# call-to-action band sits in the middle, after the process, so the action is offered again before the long tail.
ORDER = (('hero', hero), ('stats', stats), ('services', services), ('pricelist', pricelist), ('gallery', gallery),
         ('about', about), ('team', team), ('process', process), ('cta', cta), ('testimonials', testimonials),
         ('faq', faq), ('contact', contact))
REQUIRED = ('title', 'description', 'name', 'phone', 'direction', 'hero')

# Warehouse 123: the skeleton of each page type (output_profile/page_types.json) is data this library consumes. It may
# name only sections that are in ORDER; a skeleton naming one the library does not render stops the import.
from ..output_profile import page_types as PAGE_TYPES      # noqa: E402  (after ORDER, which it is checked against)


def check_page_types() -> None:
    PAGE_TYPES.check(PAGE_TYPES._DATA, [k for k, _ in ORDER])


check_page_types()

# Variety (the owner, 2026-11-20: "מגוון בהכול ברמה הכי גבוהה"): every section with more than one designed layout. The
# first option is the default; elegant keeps its centred hero. A business gets its own combination, stable across builds:
# what the content names wins, the rest comes from its name -- two businesses on one palette do not look alike.
LAYOUTS = {'hero': ('split', 'banner'), 'services': ('cards', 'list'), 'process': ('steps', 'timeline'),
           'faq': ('aside', 'stacked'), 'testimonials': ('grid', 'feature')}


def layout_for(c: dict) -> dict:
    """{axis: variant}. A named axis or variant the library does not have raises (never a silent default)."""
    given = c.get('layout') or {}
    bad = {k: v for k, v in given.items() if k not in LAYOUTS or v not in LAYOUTS[k]}
    if bad:
        raise ValueError(f'unknown layout {bad!r}; the library has {LAYOUTS!r}')
    seed = hashlib.sha256(str(c.get('layout_seed') or c['name']).encode('utf-8')).digest()     # layout_seed: the name as typed, quotes and all
    out = {k: given.get(k) or opts[seed[i] % len(opts)] for i, (k, opts) in enumerate(LAYOUTS.items())}
    if c['direction'] == 'elegant':
        out['hero'] = 'split'       # elegant's hero is its centred block; a banner would undo the direction
    return out


def tones(keys: list[str], direction: str) -> dict[str, str]:
    """Background tone of every rendered section, from its position: plain and tint alternate (the numbers strip, when
    shown, is the first tinted beat; otherwise the first section after the hero is tinted), the process is the page's one primary-coloured beat (not in the restrained elegant
    direction), the call-to-action band sits on plain. Two neighbours on the same tone share their padding
    (section--flush), so no gap is ever doubled."""
    out, prev, n = {}, None, (1 if 'stats' in keys else 0)   # the numbers strip counts as the first tinted beat
    for k in keys:
        if k in ('hero', 'stats'):
            continue
        if k == 'process' and direction != 'elegant':
            tone, n = 'section--primary', 1
        elif k == 'cta':
            tone, n = '', 0
        else:
            tone, n = ('section--tint', '')[n % 2], n + 1
        out[k] = tone + (' section--flush' if prev == tone else '')
        prev = tone
    return out


def _schema(c: dict) -> str:
    """schema.org LocalBusiness from the given facts only (a fact not given is not written)."""
    kind = c.get('schema_type', 'LocalBusiness')
    if not re.fullmatch(r'[A-Z][A-Za-z]+', kind):
        raise ValueError(f'schema_type {kind!r} is not a schema.org type name')
    data = {'@context': 'https://schema.org', '@type': kind, 'name': c['name'], 'description': c['description'],
            'telephone': c['phone']}
    for key, prop in (('email', 'email'), ('address', 'address'), ('hours', 'openingHours')):
        if c.get(key):
            data[prop] = c[key]
    raw = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')
    return f'<script type="application/ld+json">{raw}</script>'


MORE_ARROW = 'arrow'
SITE_KEYS = {'kind', 'current', 'pages', 'head', 'href', 'more'}


def _check_site(site: dict, order) -> None:
    """A multi-page site's context for one page (site_plan.site_pages builds it). Anything else raises."""
    if not isinstance(site, dict) or set(site) != SITE_KEYS:
        raise ValueError(f'site must name exactly {sorted(SITE_KEYS)}')
    ids = [p.get('id') for p in site['pages']]
    if site['current'] not in ids or len(set(ids)) != len(ids) or any(not p.get('file') or not p.get('label') for p in site['pages']):
        raise ValueError(f'site pages {ids!r}: every page needs an id, a file and a label, and the current page is one of them')
    if order is None:
        raise ValueError('a page of a multi-page site is rendered with its own section order')
    if site['head'] is not None and (not order or order[0] != site['head'] or 'hero' in order):
        raise ValueError(f"an inner page opens with its own section {site['head']!r} and has no hero; its order is {order!r}")
    if site['head'] is None and site['current'] != ids[0]:
        raise ValueError('only the first page of a site (the home page) opens with the hero')


def page(content: dict, contract: dict, order: list[str] | None = None, windows=(),
         draft: dict | None = None, page_type: str | None = None, site: dict | None = None,
         design_css: str | None = None) -> tuple[str, list[str]]:
    """(html, skipped section keys). `contract` is a G-APPLE contract (contract.build). `order` is the customer's own
    outline as section keys (the hero always opens the page); without it, ORDER. `windows` are the approved window ids
    (window_catalog), each one of RENDERED_WINDOWS. A missing required fact, an unknown section key, an unknown art
    direction or a window the library does not render raises; nothing is filled in silently.

    `page_type` (warehouse 123): one of output_profile.page_types.TYPES. The page then takes that type's skeleton as its
    order (the customer's own `order`, when given, still wins), raises when the content lacks a section the type cannot do
    without, says in `skipped` a section it has content for that the skeleton leaves out, and carries data-page-type.
    Without it the page is byte-identical to what it was before the keyword existed (tests/test_page_types.py).

    `site` (the owner, 2026-12-01; site_plan.site_pages): this page is one of a multi-page site. The header, the phone's
    sheet menu and the footer then link the site's pages (the current one marked), `order` is this page's own sections,
    an inner page (site['head'] names its opening section) has no hero and its opening section carries the page's h1,
    a section in site['more'] ends with a link to its full page, and links to a section on another page go there
    (site['href']). Without `site` the page is byte-identical to what it was before the keyword existed
    (tests/test_site_plan.py).

    `design_css` (the website crew, OMNI_SITE_CREW=owner; site_content/page_developer.py): the page's design layer, written for
    this business. The page then carries the library's base layer (layers(), BASE_CSS) and, after the channel rules, this
    stylesheet in place of the library's own design layer (DESIGN_CSS: the art directions' skins). The caller has already
    held it to site_content/css_guard.py. Without it the page is byte-identical to what it was before the keyword existed
    (tests/test_site_crew_design.py).

    `draft` (the direction sketch, S6.3): {'ribbon': the draft ribbon's text}. The page then carries the ribbon and a
    noindex meta, and a section whose content is {'outline': True, 'title': ...} is rendered as an outline block. Without
    `draft` the page is byte-identical to what it was before the keyword existed (tests/test_direction_sketch.py)."""
    c = content
    _need(c, REQUIRED, 'page')
    if draft is not None and not (isinstance(draft, dict) and draft.get('ribbon')):
        raise ValueError("draft needs {'ribbon': text}")
    skeleton = PAGE_TYPES.skeleton(page_type) if page_type is not None else None     # an unknown type raises
    if skeleton is not None:
        absent = [k for k in skeleton['required_sections'] if not c.get(k)]
        if absent:
            raise ValueError(f'page type {page_type!r} cannot do without {absent}; give them or choose another type '
                             '(a section is given in full or left out; nothing is filled in)')
        if order is None:
            order = list(skeleton['sections'])
    outlined = {k for k, v in c.items() if draft is not None and is_outline(v)}
    window_html = windows_markup(windows)
    inner = None                       # the opening section of an inner page of a multi-page site
    if site is not None:
        if draft is not None or page_type is not None:
            raise ValueError('a page of a multi-page site is neither a draft nor a page type')
        _check_site(site, order)
        inner = site['head']
        c = dict(c, _site_href=dict(site['href']))
    sequence = ORDER
    if order is not None:
        known = dict(ORDER)
        unknown = [k for k in order if k not in known]
        if unknown or len(set(order)) != len(order):
            raise ValueError(f'outline {order!r}: unknown or repeated sections {unknown}')
        keys = ([] if inner else ['hero']) + [k for k in order if k != 'hero']
        sequence = tuple((k, known[k]) for k in keys) + tuple((k, f) for k, f in ORDER if k not in keys)
    direction = c['direction']
    if direction not in DIRECTIONS['directions']:
        raise ValueError(f'unknown art direction {direction!r}')
    merge = (direction == 'elegant' and not inner and has_panel(c) and bool(stats_shown(c))
             and (order is None or 'stats' in order))
    rendered, skipped = [], []
    for key, fn in sequence:
        if key == 'stats' and merge:
            skipped.append('stats:merged into the hero panel (elegant)')
        elif inner and key == 'hero':
            continue                    # an inner page of a site has no hero: its opening section carries the h1
        elif (order is None or key in order or key == 'hero') and c.get(key) and (key != 'stats' or stats_shown(c)):
            rendered.append(key)
        elif skeleton is not None and key not in order and c.get(key):
            skipped.append(f'{key}:not in the {page_type} skeleton')
        else:
            skipped.append(key)
    placement, motion = c.get('placement'), c.get('motion', 'none')
    if placement is not None and placement not in PLACEMENTS:
        raise ValueError(f'unknown placement {placement!r}; one of {PLACEMENTS}')
    if motion not in MOTIONS:
        raise ValueError(f'unknown motion {motion!r}; one of {MOTIONS}')
    if c.get('map'):
        _map_data(c['map'])
        if 'contact' not in rendered:
            skipped.append('map:the page has no contact section to hold it')
    if placement in ('full', 'fixed') and not c['hero'].get('image') and not inner:
        skipped.append(f'placement:{placement} needs a hero picture; the page keeps its standard hero')
    if placement == 'grid' and 'gallery' not in rendered:
        skipped.append('placement:grid has no gallery on this page')
    if placement == 'split' and not (c.get('about', {}).get('image') or 'gallery' in rendered):
        skipped.append('placement:split has no about picture and no gallery to alternate')
    video = None if inner else c['hero'].get('video')
    if video is not None:               # warehouse 137: a video outside the limits or not the site's own file raises here
        HV.page_video(video)
        if c['hero'].get('video_portrait') is not None:
            HV.page_video(c['hero']['video_portrait'])
        if not c['hero'].get('image'):
            raise ValueError('a hero video needs the hero picture: it is the poster a phone and reduced motion show')
        c = dict(c, _scrim=HV.scrim(contract['tokens']), _lang=LANG_OF_SCRIPT[page_fonts(contract)[0]])
    c = dict(c, _merged=('stats',) if merge else (), _layout=layout_for(c))
    kept, dropped = about_facts(c, rendered) if c.get('about') and 'about' not in outlined else ([], [])
    if inner:                           # no hero panel on this page: nothing was said before the about facts
        kept, dropped = list((c.get('about') or {}).get('facts') or ()), []
    skipped += [f'about.facts:{k} (already shown)' for k in dropped]
    # a number the panel already shows is said once; the strip's copy is left out and reported
    if not inner:
        skipped += [f'stats:{v} (shown in the hero panel)' for v, _ in c.get('stats') or () if v == c['hero'].get('panel_figure')]
    tone = tones(rendered, direction)
    if inner:                           # the page's opening section sits on the plain page, under the header
        tone = {inner: 'section--page', **tones(rendered[1:], direction)}
    fns = dict(sequence)
    special = {'hero': lambda: hero(c, '', direction, merge), 'about': lambda: about(c, tone.get('about', ''), kept),
               **{k: (lambda k=k: outline_block(k, tone.get(k, ''), c[k])) for k in outlined if k in rendered}}

    def one(k: str) -> str:
        block = special[k]() if k in special else fns[k](c, tone.get(k, ''))
        more = (site['more'] if site is not None else {}).get(k)
        if more:                        # a teaser on the home page: one link to the section's full page
            end = '</div></section>'
            if not block.endswith(end):
                raise ValueError(f'section {k!r} cannot carry a link to its full page')
            block = (block[:-len(end)] + f'<p class="more"><a class="btn btn-secondary" href="{ea(more["href"])}">'
                     f'<span>{e(more["label"])}</span>{_icon(MORE_ARROW)}</a></p>' + end)
        return block
    body = ''.join(one(k) for k in rendered)
    if (inner or not c['hero'].get('image')) and not c.get('brand_image'):
        # no hero photo and no brand image: the page's first image is the first one the browser meets -- not deferred.
        # With a brand image in the header THAT is the first image (eager); G4 allows one, every later one is lazy.
        body = body.replace(' loading="lazy"', ' loading="eager"', 1)
    pack = bool(c.get('motion_pack'))          # the owner's motion pack (site_motion.py); absent for every other account: nothing below changes
    if pack:
        from .. import site_motion as SM
    if motion == 'scroll':
        if pack:
            body = SM.mark_sections(body)      # a section of repeated items arrives item by item, any other fades in whole
        else:
            body = body.replace('<section class="section', '<section data-reveal class="section')   # the sections after the hero fade in
    script, locked = page_fonts(contract)
    if locked is not None:
        single = locked['display']['weights'] == [400]
    else:
        single = any(n in contract['tokens'].get('--font-display', '') for n in DIRECTIONS['single_weight_display'])
    ribbon = f'<div class="draft-ribbon" role="note">{e(draft["ribbon"])}</div>' if draft is not None else ''
    # an inner page has no hero (#top): the phone action bar steps aside while the page's opening section is on screen
    script_tag = SCRIPT.replace('document.getElementById("top")', 'document.querySelector("main>section")') if inner else SCRIPT
    if inner and script_tag == SCRIPT:
        raise ValueError('the page script no longer names the hero: an inner page cannot point it at its opening section')
    header_html = header(c, rendered, site)
    # a draft (the sketch preview) is served with `sandbox` and a CSP that admits no file of the site: it runs no script and
    # may not load menu.css, so it keeps the plain <details> menu and links neither file
    has_menu = 'class="menu' in header_html and draft is None
    markup = (f'{ribbon}<a class="skip" href="#main">דלגו לתוכן</a>{window_html}{header_html}'
              f'<main id="main">{body}</main>{footer(c, rendered, site)}{mobile_bar(c)}{script_tag}'
              f'{(HV.SCRIPT_PHONES if "data-hero-video-phones" in body else HV.SCRIPT) if "data-hero-video" in body else ""}'
              f'{OR.script_tags(OR.MENU) if has_menu else ""}'
              f'{OR.script_tags(OR.MOTION) if motion == "scroll" else ""}'
              f'{SM.SCRIPT if pack else ""}'
              f'{OR.script_tags(OR.MAP) if c.get("map") and "contact" in rendered else ""}')
    T.check_headings(markup, script)            # a heading longer than its script's limit raises (warehouse 129)
    classes = {k for m in re.findall(r'class="([^"]*)"', markup) for k in m.split()}
    channel_css = CH.CSS if 'class="chans ' in markup else ''      # warehouse 155: only a page that draws channels
    library_css = CSS if design_css is None else BASE_CSS          # the crew's page: the base layer, then its own design layer
    language = contract.get('language_values')                      # the project's design language (design_system.py): how a box is drawn
    surface_css = language['surface_css'] if language else ''
    crew_css = '' if design_css is None else f'\n{design_css}'
    attrs = {'data-direction': direction, **({'data-display-weight': 'regular'} if single else {})}
    head = (f'<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(c["title"])}</title><meta name="description" content="{ea(c["description"])}">'
            f'<meta property="og:title" content="{ea(c["title"])}"><meta property="og:description" content="{ea(c["description"])}">'
            f'<meta property="og:type" content="website"><meta property="og:locale" content="{T.script(script)["og_locale"]}">'
            f'{"<meta name=robots content=noindex>" if draft is not None else ""}'
            f'{LP.head_links() if c.get("brand_kit") else ""}'
            f'{font_links(contract)}<style>{contract["css"]}\n{purge(library_css, classes, attrs) if PURGE else library_css}{channel_css}{surface_css}{crew_css}'
            f'{SM.css(hero_picture=bool(c["hero"].get("image")) and not inner) if pack else ""}</style>'
            f'{OR.style_tags(OR.MENU_CSS) if has_menu else ""}'
            f'{"" if inner else _schema(c)}')            # the business's structured data is said once, on the home page
    doc = (f'<!doctype html><html {T.html_attrs(script)}><head>{head}</head>'
           f'<body data-direction="{direction}" data-148-kit="section-library/{LIBRARY_VERSION}" '
           f'{f"data-page-type={page_type} " if page_type else ""}'
           f'{f"""data-site="{ea(site["kind"])}" data-page="{ea(site["current"])}" """ if site is not None else ""}'
           f'{f"data-placement={placement} " if placement else ""}'
           f'data-layout="{" ".join(f"{k}:{v}" for k, v in c["_layout"].items())}"'
           f'{" data-display-weight=regular" if single else ""}>{markup}</body></html>')
    from ..bidi_ranges import wrap_ranges        # "09:00–18:00" stays in its order on a right-to-left page
    return wrap_ranges(doc), skipped


# ---- the legal page (warehouse 127, acceptance 6; DECISIONS.md question 13) ------------------------------------------------
LEGAL_BACK_TEXT = 'חזרה לדף הבית'
LEGAL_SKIP_TEXT = 'דלגו לתוכן'
LEGAL_REQUIRED = ('title', 'lead', 'notice', 'sections')


def _legal_list(items: list[str], attrs: str = '') -> str:
    return f'<ul{attrs}>' + ''.join(f'<li>{e(i)}</li>' for i in items) + '</ul>'


def legal_page(c: dict, contract: dict, legal: dict) -> str:
    """The legal page of a site, as one document, with the same head, fonts, contract and style as the home page. `legal`
    is site_content.legal's public document: a title, a lead, the notice that this is not legal advice, and sections of
    paragraphs and lists the platform knows (what the site collects, who is responsible, what was checked for
    accessibility). The owner's questions for a lawyer are NOT part of it: they are for the business owner, not for a
    visitor, and live in content/legal.json (review of #568). A missing part raises; nothing is filled in. The page
    carries no script, no form, no image and no phone or e-mail link of its own: it links back to the home page, where the
    business's contact details are (so the gates that judge a business page -- PRO, G11 -- have nothing to judge here)."""
    _need(c, ('title', 'description', 'name', 'direction'), 'legal page')
    _need(legal, LEGAL_REQUIRED, 'legal page')
    script, _ = page_fonts(contract)
    sections = ''
    for s in legal['sections']:
        _need(s, ('id', 'title'), 'legal section')
        body = ''.join(f'<p>{e(p)}</p>' for p in s.get('paragraphs') or ())
        body += _legal_list(s['items']) if s.get('items') else ''
        sections += f'<h2 id="{ea(s["id"])}">{e(s["title"])}</h2>{body}'
    head_block = (f'<div class="section-head"><h1 class="title" id="legal-title">{e(legal["title"])}</h1>'
                  f'<p class="lead">{e(legal["lead"])}</p></div>')
    notice = f'<p class="legal-notice" role="note">{e(legal["notice"])}</p>'
    body = (f'<section class="section" id="legal" aria-labelledby="legal-title"><div class="wrap legal-doc">'
            f'{head_block}{notice}{sections}</div></section>')
    header_ = (f'<header class="site-header"><div class="wrap"><a class="brand" href="index.html"><b>{e(c["name"])}</b></a>'
               f'<div class="header-actions"><a class="btn btn-secondary" href="index.html">{LEGAL_BACK_TEXT}</a></div>'
               f'</div></header>')
    year = f'{e(c["year"])} ' if c.get('year') else ''
    foot = (f'<footer class="site-footer"><div class="wrap"><p class="legal">© {year}{e(c["name"])} · '
            f'<a href="index.html">{LEGAL_BACK_TEXT}</a></p></div></footer>')
    markup = f'<a class="skip" href="#main">{LEGAL_SKIP_TEXT}</a>{header_}<main id="main">{body}</main>{foot}'
    T.check_headings(markup, script)
    classes = {k for m in re.findall(r'class="([^"]*)"', markup) for k in m.split()}
    attrs = {'data-direction': c['direction']}
    head = ('<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(legal["title"])} – {e(c["name"])}</title><meta name="description" content="{ea(legal["lead"])}">'
            f'<meta property="og:title" content="{ea(legal["title"])} – {ea(c["name"])}">'
            f'<meta property="og:description" content="{ea(legal["lead"])}">'
            f'<meta property="og:type" content="website"><meta property="og:locale" content="{T.script(script)["og_locale"]}">'
            f'{font_links(contract)}<style>{contract["css"]}\n{purge(CSS, classes, attrs) if PURGE else CSS}</style>')
    return (f'<!doctype html><html {T.html_attrs(script)}><head>{head}</head>'
            f'<body data-direction="{c["direction"]}" data-148-kit="section-library/{LIBRARY_VERSION}">{markup}</body></html>')
