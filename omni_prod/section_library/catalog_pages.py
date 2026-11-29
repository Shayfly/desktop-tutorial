"""The catalog of any business as pages: a section on the home page and the catalog's own static pages.

`content['catalog']` (site_content.catalog.Catalog.to_dict plus the section's words) is the whole input; nothing here
writes a price, an item, an option or a tag: what the customer wrote is shown, what the customer did not write is not.
  home      `catalog` section: the category cards (each a link to the category's page) and one button to the catalog's
            own page. It is a section of ORDER (after the price list), so the customer's outline and the menu follow it.
  pages     `{dir}/index.html` (every category as a card) and one page per category page (`{dir}/{slug}.html`, then
            `{slug}-2.html` ... when a category holds more than PAGE_SIZE items): breadcrumb, a sticky strip of the other
            categories (the current one marked aria-current), the items with price, options, tags, and links back.
All links are document-relative (`../`, `./`, `pasta.html`), so the site works at the root of a host or under a path;
a directory is served as `{dir}/` (index.html). Right to left, headings in order (one h1 per page), every target at
least 44 px, text in the contract's tokens. The library's own CSS carries the rules (library.css, "catalog").
"""
from __future__ import annotations

import re

from .. import typography as T


def _lib():
    from .. import section_library as L
    return L


CURRENT = ' aria-current="page"'


def _count(n: int) -> str:
    return 'פריט אחד' if n == 1 else f'{n} פריטים'


def home_section(c: dict, tone: str) -> str:
    L = _lib()
    d = c['catalog']
    L._need(d, ('title', 'categories', 'dir', 'label'), 'catalog')
    cards = ''.join(
        f'<li><a class="cat-card" href="{L.ea(d["dir"])}/{L.ea(cat["pages"][0]["file"])}"><h3>{L.e(cat["title"])}</h3>'
        f'<span class="cat-count"><span>{_count(cat["count"])}</span><span class="cat-go" aria-hidden="true">←</span></span></a></li>'
        for cat in d['categories'])
    more = f'<p class="cat-more"><a class="btn btn-primary" href="{L.ea(d["dir"])}/">לכל ה{L.e(d["label"])}</a></p>'
    return L._section('catalog', tone, f'{L._head(d, "catalog")}<ul class="cat-cards">{cards}</ul>{more}')


# ---- the catalog's own pages ----------------------------------------------------------------------------------------------
def _price_block(item: dict) -> str:
    L = _lib()
    v = item['variants']
    if not v:
        return ''
    if len(v) == 1:
        return f'<span class="price"><bdi>{L.e(v[0][1])}</bdi></span>'
    rows = ''.join(f'<span>{(L.e(label) + " ") if label else ""}<b class="price"><bdi>{L.e(price)}</bdi></b></span>'
                   for label, price in v)
    return f'<div class="dish-prices">{rows}</div>'


def _options(item: dict) -> str:
    L = _lib()
    out = ''
    for g in item['options']:
        label = g['label'] or 'אפשרויות'
        choices = ''.join(f'<li class="opt"><bdi>{L.e(text)}</bdi>'
                          + (f'<span class="opt-extra"><bdi>+{L.e(extra.lstrip("+ "))}</bdi></span>' if extra else '') + '</li>'
                          for text, extra in g['choices'])
        out += f'<div class="opts"><p class="opts-label">{L.e(label)}</p><ul class="opt-list">{choices}</ul></div>'
    return out


def _dish(item: dict) -> str:
    L = _lib()
    bits = [' · '.join(item['meta'])] if item['meta'] else []
    if item['desc']:
        bits.append(item['desc'])
    desc = f'<p class="dish-desc">{L.e(" · ".join(b for b in bits if b))}</p>' if bits else ''
    tags = ('<ul class="tags">' + ''.join(f'<li class="tag">{L.e(t)}</li>' for t in item['tags']) + '</ul>') if item['tags'] else ''
    out = ' is-out' if item['sold_out'] else ''
    return (f'<li class="dish{out}"><div class="dish-head"><h2><bdi>{L.e(item["name"])}</bdi></h2>{_price_block(item)}</div>'
            f'{desc}{tags}{_options(item)}</li>')


def _header(c: dict, d: dict) -> str:
    L = _lib()
    return (f'<header class="site-header"><div class="wrap"><a class="brand brand--solo" href="../"><b>{L.e(c["name"])}</b></a>'
            f'<div class="header-actions"><a class="btn btn-secondary" href="./">{L.e(d["label"])}</a>'
            f'{L._call(c, cls="btn btn-primary header-call")}</div></div></header>')


def _crumbs(c: dict, d: dict, here: str, via: tuple[str, str] | None = None) -> str:
    L = _lib()
    trail = f'<li><a href="../">דף הבית</a></li><li><a href="./">{L.e(d["label"])}</a></li>'
    if via:
        trail += f'<li><a href="{L.ea(via[0])}">{L.e(via[1])}</a></li>'
    return f'<nav class="crumbs" aria-label="פירורי לחם"><ol>{trail}<li aria-current="page">{L.e(here)}</li></ol></nav>'


def _strip(d: dict, current: str | None) -> str:
    L = _lib()
    chips = ''.join(f'<li><a href="{L.ea(cat["pages"][0]["file"])}"'
                    f'{CURRENT if cat["slug"] == current else ""}>{L.e(cat["title"])}</a></li>'
                    for cat in d['categories'])
    return (f'<nav class="cat-nav" aria-label="קטגוריות ב{L.ea(d["label"])}"><div class="wrap"><ul>{chips}</ul></div></nav>')


STRIP_SCRIPT = ('<script>var a=document.querySelector(".cat-nav [aria-current]");'
                'if(a&&a.scrollIntoView){a.scrollIntoView({inline:"center",block:"nearest"});}</script>')


def _document(c: dict, contract: dict, *, title: str, description: str, body: str, tail: str = '') -> str:
    L = _lib()
    markup = (f'<a class="skip" href="#main">דלגו לתוכן</a>{body}{tail}')
    script, locked = L.page_fonts(contract)
    T.check_headings(markup, script)
    if locked is not None:
        single = locked['display']['weights'] == [400]
    else:
        single = any(n in contract['tokens'].get('--font-display', '') for n in L.DIRECTIONS['single_weight_display'])
    classes = {k for m in re.findall(r'class="([^"]*)"', markup) for k in m.split()}
    attrs = {'data-direction': c['direction'], **({'data-display-weight': 'regular'} if single else {})}
    css = L.purge(L.CSS, classes, attrs) if L.PURGE else L.CSS
    head = (f'<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{L.e(title)}</title><meta name="description" content="{L.ea(description)}">'
            f'<meta property="og:title" content="{L.ea(title)}"><meta property="og:description" content="{L.ea(description)}">'
            f'<meta property="og:type" content="website"><meta property="og:locale" content="{T.script(script)["og_locale"]}">'
            f'{L.font_links(contract)}<style>{contract["css"]}\n{css}</style>')
    doc = (f'<!doctype html><html {T.html_attrs(script)}><head>{head}</head>'
           f'<body data-direction="{c["direction"]}" data-148-kit="section-library/{L.LIBRARY_VERSION}"'
           f'{" data-display-weight=regular" if single else ""}>{markup}</body></html>')
    from ..bidi_ranges import wrap_ranges
    return wrap_ranges(doc)


def _footer(c: dict) -> str:
    L = _lib()
    return L.footer(dict(c, nav=()), [])


def index_page(c: dict, contract: dict) -> str:
    L = _lib()
    d = c['catalog']
    cards = ''.join(f'<li><a class="cat-card" href="{L.ea(cat["pages"][0]["file"])}"><h2>{L.e(cat["title"])}</h2>'
                    f'<span class="cat-count"><span>{_count(cat["count"])}</span><span class="cat-go" aria-hidden="true">←</span></span></a></li>'
                    for cat in d['categories'])
    body = (f'{_header(c, d)}<main id="main" class="catalog-page"><div class="wrap">{_crumbs(c, d, d["label"])}'
            f'<div class="catalog-head"><h1 class="title">{L.e(d["label"])} – {L.e(c["name"])}</h1>'
            f'{"<p class=lead>" + L.e(d["lead"]) + "</p>" if d.get("lead") else ""}</div>'
            f'<ul class="cat-cards">{cards}</ul>'
            f'<div class="catalog-foot"><a class="btn btn-secondary" href="../">{L._icon("arrow")}<span>חזרה לדף הבית</span></a></div>'
            f'</div></main>{_footer(c)}')
    return _document(c, contract, title=f'{d["label"]} – {c["name"]}', description=f'{d["label"]} של {c["name"]}', body=body)


def category_pages(c: dict, contract: dict) -> dict[str, str]:
    """{file name: html} of every page of every category."""
    L = _lib()
    d = c['catalog']
    cats = d['categories']
    out = {}
    for n, cat in enumerate(cats):
        pages = cat['pages']
        for p, page in enumerate(pages):
            dishes = ''.join(_dish(i) for i in page['items'])
            first = pages[0]['file']
            here = cat['title'] if len(pages) == 1 else f'{cat["title"]} – עמוד {p + 1}'
            pager = ''
            if len(pages) > 1:
                links = ''.join(f'<a class="btn {"btn-primary" if q == p else "btn-secondary"}" href="{L.ea(pg["file"])}"'
                                f'{CURRENT if q == p else ""}>עמוד {q + 1}</a>' for q, pg in enumerate(pages))
                pager = f'<nav class="catalog-foot" aria-label="עמודי הקטגוריה">{links}</nav>'
            foot = [f'<a class="btn btn-secondary" href="./">{L._icon("arrow")}<span>חזרה ל{L.e(d["label"])}</span></a>']
            if n + 1 < len(cats):
                nxt = cats[n + 1]
                foot.append(f'<a class="btn btn-primary" href="{L.ea(nxt["pages"][0]["file"])}"><span>הבא: {L.e(nxt["title"])}</span>'
                            f'<span aria-hidden="true">←</span></a>')
            body = (f'{_header(c, d)}{_strip(d, cat["slug"])}<main id="main" class="catalog-page"><div class="wrap">'
                    f'{_crumbs(c, d, here if p else cat["title"], (first, cat["title"]) if p else None)}'
                    f'<div class="catalog-head"><h1 class="title">{L.e(cat["title"])}</h1>'
                    f'<p class="lead">{_count(cat["count"])}{f" · עמוד {p + 1} מתוך {len(pages)}" if len(pages) > 1 else ""}</p></div>'
                    f'<ul class="dishes">{dishes}</ul>{pager}'
                    f'<div class="catalog-foot">{"".join(foot)}</div></div></main>{_footer(c)}')
            out[page['file']] = _document(c, contract, title=f'{here} – {c["name"]}',
                                          description=f'{cat["title"]} – {d["label"]} של {c["name"]}', body=body, tail=STRIP_SCRIPT)
    return out


def pages(c: dict, contract: dict) -> dict[str, str]:
    """{path under public/: html}: the catalog's index and every category page."""
    d = c['catalog']
    out = {f'{d["dir"]}/index.html': index_page(c, contract)}
    out.update({f'{d["dir"]}/{name}': html for name, html in category_pages(c, contract).items()})
    return out
