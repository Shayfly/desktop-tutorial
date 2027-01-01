"""A website of several pages in the free design (OMNI_SITE_FREE_PAGES = off | owner, default off).

The free page (full_page.py) is one page. With this flag, a request the approved reading gave several pages (no catalogue, shop,
booking or stored data) is written by the same developer, with the same director, gates and reviewer, one call a page:

  * the pages are decided by code from the approved request (plan_pages), so the approval card shows the very list that is
    built; never more than MAX_PAGES, and a request for more is said on the card and stays on the library;
  * the art director writes ONE brief for the whole site (one look, one logo, one picture plan), with the sections of each page;
  * the home page is written first. Its header, footer, shared stylesheet and shared script are copied by the platform into
    every other page (stitch), so the logo, menu and footer cannot differ between pages;
  * every page is judged by the same rules as the single page, pressed in a browser at 390 and 1280, and the menu is followed
    page by page on a phone (NAV_PROBE).

Flag off, nothing here runs: the pages of a request stay on the library.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, replace
from decimal import Decimal

from ..browser_probe import BROWSER_PROFILE
from ..sandbox_script import staged_script
from . import claims as C
from . import full_page as FP
from . import legal as LEGAL
from . import render as R

_LOG = logging.getLogger(__name__)

FLAG = 'OMNI_SITE_FREE_PAGES'
MODES = ('off', 'owner')
MAX_PAGES = 5                      # the reviewers' capture holds the same number (visual_qa.MAX_FULL_PAGES, asserted in the tests)
MAX_SECTIONS_PER_PAGE = 4          # the director's plan: the single page's 12 would leave two sections to a page of a site of five
NAV_MARK = 'OMNI_FREE_PAGES_NAV '
# page id -> (the menu's Hebrew label, the file). The order here is the menu's order.
PAGES = {
    'home': ('בית', 'index.html'), 'services': ('שירותים', 'services.html'), 'menu': ('תפריט', 'menu.html'),
    'products': ('מוצרים', 'products.html'), 'pricing': ('מחירון', 'pricing.html'), 'portfolio': ('תיק עבודות', 'portfolio.html'),
    'projects': ('פרויקטים', 'projects.html'), 'courses': ('קורסים', 'courses.html'), 'gallery': ('גלריה', 'gallery.html'),
    'about': ('אודות', 'about.html'), 'team': ('הצוות', 'team.html'), 'testimonials': ('המלצות', 'testimonials.html'),
    'clients': ('לקוחות', 'clients.html'), 'events': ('אירועים', 'events.html'), 'news': ('חדשות', 'news.html'),
    'careers': ('דרושים', 'careers.html'), 'blog': ('בלוג', 'blog.html'), 'faq': ('שאלות נפוצות', 'faq.html'),
    'contact': ('צור קשר', 'contact.html'),
}
# the pages of a business the customer did not name pages for, by the kind of its palette (section_library.site_plan)
# in the order a smaller number keeps them: the contact page before the about page
DEFAULTS = {'restaurant': ('menu', 'contact', 'about'), 'shop': ('products', 'contact', 'about'),
            'office': ('services', 'contact', 'about')}
FILLERS = ('gallery', 'faq')       # added, in this order, when the customer's number is larger than the defaults
TOO_MANY = 'more_than_max_pages'
OWN_OUTLINE = 'own_outline'


def mode() -> str:
    """OMNI_SITE_FREE_PAGES: off | owner. Any other value raises; never a silent default."""
    value = os.environ.get(FLAG, 'off').strip().lower()
    if value not in MODES:
        raise ValueError(f'{FLAG} must be one of {MODES}, not {value!r}')
    return value


# ---- which pages -------------------------------------------------------------------------------------------------------------
def plan_pages(text: str, kind: str, count: int | None) -> tuple[tuple, str]:
    """(((id, file, label), ...), '') of the site, or ((), TOO_MANY). `text`: the customer's own words; `count`: the number of
    pages he wrote, None when he wrote none. Pure."""
    from ..section_library import site_plan as SP
    named = SP._named_pages((text or '').lower()) & set(PAGES) - {'home'}
    base = list(DEFAULTS.get(kind, DEFAULTS['office']))
    chosen = set(named)
    if count:
        for page in [*base, *FILLERS]:
            if len(chosen) + 1 >= count:
                break
            chosen.add(page)
    elif not chosen:
        chosen = set(base)
    total = max(len(chosen) + 1, count or 0)
    if total > MAX_PAGES:
        return (), TOO_MANY
    order = [p for p in PAGES if p == 'home' or p in chosen]          # PAGES ends at the contact page, and so does the menu
    return tuple((p, PAGES[p][1], PAGES[p][0]) for p in order), ''


LINE_PREFIX = 'Free design pages v1: '           # the approved page list, in the approved block (S5)


def stated_count(text: str, evidence: str) -> int:
    """The largest number of pages the customer wrote, 0 for none: the reading's quote, and a number attached to the site in
    his own words. Every number word of section_library.site_plan, not only up to six."""
    from ..section_library import site_plan as SP
    words = {**SP._NUMBER_WORDS, 'eleven': 11, 'twelve': 12, 'עשרים': 20}
    number = r'(\d{1,3}|' + '|'.join(sorted(words, key=len, reverse=True)) + r')'
    counted = SP._counted_site((text or '').lower()) or ''
    found = [0]
    for said in ((evidence or '').lower(), counted):
        for m in re.finditer(r'(?<!\d)' + number + r'[\s-]+(?:עמודים|עמודי|דפים|pages?(?![a-z]))', said):
            found.append(int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)])
        for m in re.finditer(number + r'[\s-]+pages?[\s-]+(?:web[\s-]?)?site', said):
            found.append(int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)])
    return max(found)


def approved_line(prompt: str) -> str:
    """The line the API host writes into the approved block: the pages the card named. '' with the flag off or for a request
    that is no free design site of several pages."""
    if mode() != 'owner':
        return ''
    pages = pages_of_prompt(prompt)
    return LINE_PREFIX + json.dumps([p[0] for p in pages]) if pages else ''


def approved_pages(prompt: str) -> list | None:
    """The page ids the approved block carries, None when it carries none; a line that cannot be read raises."""
    from ..semantic_capabilities import _approved_block
    lines = [x for x in (_approved_block(prompt) or '').splitlines() if x.startswith(LINE_PREFIX)]
    if not lines:
        return None
    try:
        ids = json.loads(lines[-1][len(LINE_PREFIX):])
    except ValueError as exc:
        raise R.SiteRenderDefect('the approved page list cannot be read') from exc
    if not isinstance(ids, list) or not ids or any(i not in PAGES for i in ids):
        raise R.SiteRenderDefect('the approved page list cannot be read')
    return ids


def require_same_pages(found, prompt: str) -> None:
    """The builder builds the page list the card named, or nothing: the flag on one host only, or a list that reads differently
    here, stops the build before anything is bought."""
    from .reading import SiteRequestNotRead
    approved, built = approved_pages(prompt), [p[0] for p in found.free_pages] or None
    if approved != built:
        raise SiteRequestNotRead(f'the approved pages {approved} are not the pages this builder would build {built}: '
                                 f'{FLAG} is not the same on the API host and on the builder')


def applied(found, prompt: str, evidence: str = ''):
    """The reading's plan (reading.Plan) with the pages of a free design site, or as it was: only a request of several pages
    that is no catalogue and gave no outline of its own."""
    from .. import page_outline as PO
    from ..section_library import site_plan as SP
    from . import facts as Fx
    from .crew_stage import table_contract
    if found.catalogue:
        return found
    if PO.outline(prompt):                       # the customer's own outline is written as one page or by the library
        return replace(found, pages_refused=OWN_OUTLINE)
    palette = table_contract(prompt)[2]
    text = Fx.customer_text(prompt)
    stated = stated_count(text, evidence)
    count = max(found.page_count or 0, stated) or None
    pages, why = plan_pages(text, SP.DATA['palettes'].get(palette, 'office'), count)
    if why:
        return replace(found, pages_refused=why, page_count=count)
    named = SP._named_pages(text.lower())
    added = tuple(label for pid, _, label in pages if pid != 'home' and pid not in named)
    hebrew = {}
    for word, pid in SP._PAGE_NAMES_HE.items():
        hebrew.setdefault(pid, word)
    dropped = tuple(sorted(hebrew.get(pid, pid) for pid in named - set(PAGES) - {'home'}))
    return replace(found, mechanism='free_page', free_pages=pages, page_count=len(pages), pages_added=added,
                   pages_dropped=dropped)


def pages_of_prompt(prompt: str) -> tuple:
    from . import reading
    found = reading.plan_of_prompt(prompt)
    return found.free_pages if found is not None else ()


def legal_text(repository: dict, canon: dict) -> str:
    """What the legal page is written from: every page. legal.collects reads the first form it finds, so when several pages
    hold forms their fields are put first as one."""
    html = whole(repository, canon)
    bodies = LEGAL._FORM.findall(html)
    return f'<form data-wa="">{"".join(bodies)}</form>\n{html}' if len(bodies) > 1 else html


def hinted(canon: dict, failures: tuple) -> tuple:
    """Each failure names the file its finding is about; the shared parts are edited in index.html."""
    out = []
    for failure in failures:
        found = re.match(r'([a-z]+\.html):', failure.message)
        name = found.group(1) if found and found.group(1) in files_of(canon['pages']) else None
        if name is None:
            hint = 'change the page under public/ that holds what the finding names'
        elif 'is not the home page' in failure.message:
            hint = 'change public/index.html'
        else:
            hint = f'change public/{name}'
        out.append(replace(failure, evidence=hint))
    return tuple(out)


def files_of(pages) -> list[str]:
    return [p[1] for p in pages]


def whole(repository: dict, canon: dict) -> str:
    """Every page of the site, one after the other: what is judged once for the whole site."""
    return '\n'.join(repository.get('public/' + f) or '' for f in files_of(canon['pages']))


# ---- what the writer is told -------------------------------------------------------------------------------------------------
def rules(lines: list[str], state, brief) -> list[str]:
    pages = state.canon['pages']
    listed = ' | '.join(f'public/{f} ("{label}")' for _, f, label in pages)
    out = [f'This product is a website of {len(pages)} pages, each its own file: {listed}. The platform writes app.py, tests, '
           '.omni/project.json and the legal page itself and discards any you write. In this writing call write ONLY '
           'public/index.html unless a later instruction names another page; a repair edits the page a finding names.']
    out += [line for line in lines[1:] if not line.startswith('The sections the director planned')]
    out += [
        'One site, one identity. public/index.html holds exactly one <style data-148-shared> (every token, the base rules, the '
        'header, the menu, the footer and every component another page reuses), one <header data-148-part="header">, one '
        '<footer data-148-part="footer">, and when the menu needs script, one <script data-148-shared> that uses only elements '
        'of the header and footer. The platform copies these four into every other page exactly: edit them in index.html only.',
        'The header holds the logo or business name as a link to index.html and a <nav data-148-part="nav"> with a link to '
        'every page: ' + ' '.join(f'<a href="{f}">{label}</a>' for _, f, label in pages) + '. The footer links the pages too. '
        'On a phone the menu may sit behind a button (the rules for a drawer apply). Style a[aria-current="page"]: the '
        'platform marks it.',
        'Links between pages are plain relative links (about.html, contact.html#form). Each page has exactly one <h1> and a '
        '<title> of its own, and enough real text of its own; never a page of one line, never text invented to fill it.',
    ]
    sections = {p.get('id'): p for p in (brief or {}).get('pages') or () if isinstance(p, dict)}
    for pid, f, label in pages:
        planned = (sections.get(pid) or {}).get('sections') or ()
        if planned:
            out.append(f'public/{f}: the director planned these sections, each once, with this id: ' + ' | '.join(
                f'id="{s["id"]}" {s.get("name", "")}: {s.get("job", "")}' for s in planned if isinstance(s, dict)))
    return out


def generate(inner, spec, state):
    """The home page with the developer's own call, then one call for every other page, each shown the finished home page."""
    patch = list(inner.generate(spec))
    home = next((p.content for p in patch if p.path == R.PAGE), None)
    if not home:
        raise R.SiteRenderDefect(f'the writer returned no {R.PAGE}: the other pages have nothing to share')
    pages = state.canon['pages']
    patch = [p for p in patch if p.path not in {'public/' + f for _, f, _ in pages[1:]}]
    for pid, f, label in pages[1:]:
        path = 'public/' + f
        instruction = (f'\n\nNOW write ONLY {path}, the page "{label}" of this site. It is a full document '
                       '(<!doctype html>, <html lang="he" dir="rtl">, viewport meta, its own <title>). Its header, footer, '
                       '<style data-148-shared> and <script data-148-shared> are copied from index.html by the platform: leave '
                       'an empty <header data-148-part="header"></header> and <footer data-148-part="footer"></footer>, and put '
                       'in a <style> of its own only what this page adds. Use the same tokens and components. The home page, '
                       'already written:\n' + home)
        asked = replace(spec, requirements=tuple(
            replace(r, text=r.text + instruction) if r.id == FP.REQUIREMENT else r for r in spec.requirements))
        got = next((p for p in inner.generate(asked) if p.path == path and p.content), None)
        if got is None:
            raise R.SiteRenderDefect(f'the writer returned no {path}: the site would be delivered without its "{label}" page')
        patch.append(got)
    state.record['pages_written'] = [f for _, f, _ in pages]
    return tuple(patch)


# ---- the platform's shared parts ---------------------------------------------------------------------------------------------
_HEADER = re.compile(r'<header\b[^>]*\bdata-148-part="header"[^>]*>.*?</header>', re.I | re.S)
_FOOTER = re.compile(r'<footer\b[^>]*\bdata-148-part="footer"[^>]*>.*?</footer>', re.I | re.S)
_STYLE = re.compile(r'<style\b[^>]*\bdata-148-shared\b[^>]*>.*?</style>', re.I | re.S)
_SCRIPT = re.compile(r'<script\b[^>]*\bdata-148-shared\b[^>]*>.*?</script>', re.I | re.S)
_BODY = re.compile(r'<body\b[^>]*>', re.I)
_NAV = re.compile(r'<nav\b.*?</nav>', re.I | re.S)
_A = re.compile(r'<a\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.I)
_CURRENT = re.compile(r'\s+aria-current\s*=\s*(?:"[^"]*"|\'[^\']*\')', re.I)


def _part(pattern, html: str) -> str:
    found = pattern.search(html)
    return found.group(0) if found else ''


def marked(part: str, file: str) -> str:
    """The shared header or footer of one page: that page's own link says aria-current, no other."""
    def mark(found):
        return found.group(0)[:-1] + ' aria-current="page">' if f'href="{file}"' in found.group(0) else found.group(0)
    part = _A.sub(lambda m: _CURRENT.sub('', m.group(0)), part)
    if _NAV.search(part):               # in the menu only: a logo that leads home is not the menu's current item
        return _NAV.sub(lambda nav: _A.sub(mark, nav.group(0)), part)
    return _A.sub(mark, part)


def stitch(home: str, html: str, file: str) -> str:
    """One page with the home page's header, footer, shared style and shared script in place of its own. A part the home page
    does not have is left as it is: check() reports it."""
    style, header, footer, script = (_part(p, home) for p in (_STYLE, _HEADER, _FOOTER, _SCRIPT))
    if style:
        html = _STYLE.sub('', html)
        head = FP._HEAD_TAG.search(html)
        at = head.end() if head else 0                      # first in the head: the page's own rules come after and win
        html = html[:at] + '\n' + style + html[at:]
    if header:
        part = marked(header, file)
        if _HEADER.search(html):
            html = _HEADER.sub(lambda m: part, html, count=1)
        else:
            body = _BODY.search(html)
            at = body.end() if body else 0
            html = html[:at] + '\n' + part + html[at:]
    if footer:
        part = marked(footer, file)
        html = _FOOTER.sub(lambda m: part, html, count=1) if _FOOTER.search(html) else FP._at_the_end(html, part)
    if script:
        html = FP._at_the_end(_SCRIPT.sub('', html), script)
    return html


def restitch(out: dict, canon: dict, colour: str | None = None) -> dict:
    """Every page of `out` with the home page's parts, the platform's root tag, form script, names and policy."""
    home = out.get(R.PAGE)
    if not isinstance(home, str):
        return out
    for _, f, _label in canon['pages']:
        path = 'public/' + f
        html = out.get(path)
        if not isinstance(html, str):
            continue
        if f != 'index.html':
            html = FP._root_tag(html)
            if colour:
                html = re.sub(rf'--color-primary\s*:\s*{re.escape(colour)}', lambda m: f'--color-primary: {colour}', html,
                              flags=re.I)
            html = stitch(home, html, f)
        else:
            for pattern in (_HEADER, _FOOTER):
                html = pattern.sub(lambda m: marked(m.group(0), f), html, count=1)
        out[path] = FP._with_csp(FP._with_hooks(html, canon))
    return out


# ---- the platform's files ----------------------------------------------------------------------------------------------------
_SITE_TESTS = '''    def test_every_page_of_the_site_has_one_heading_and_links_that_are_served(self):
        self.assertEqual(sorted(self.pages), sorted(FACTS["pages"]))
        for name, page in self.pages.items():
            shown = re.sub(r"(?s)<(script|style)\\b.*?</\\1>", "", page)
            self.assertEqual(len(re.findall(r"<h1\\b", shown)), 1, name)
            header = re.search(r"(?s)<header\\b.*?</header>", shown).group(0)
            for other in FACTS["pages"]:
                self.assertIn('href="%s"' % other, header, name)
            for href in sorted(set(re.findall(r'<a\\b[^>]*\\bhref="([^"#:]+)(?:#[^"]*)?"', shown))):
                with urllib.request.urlopen(self.base + "/" + href, timeout=10) as r:
                    self.assertEqual(r.status, 200, name + " -> " + href)

'''


def test_site(files: list[str]) -> str:
    """The fixed tests of a free design site: the single page's, the facts read from every page, plus the menu and links."""
    if R.TEST_SITE.count(R._TEXT_LINE) != 1 or R.TEST_SITE.count(R._BEFORE_TEST) != 1:
        raise R.SiteRenderDefect('the fixed tests no longer hold the lines a multi-page site extends')
    return R.TEST_SITE.replace(R._TEXT_LINE, R._SITE_TEXT).replace(R._BEFORE_TEST, _SITE_TESTS + R._BEFORE_TEST)


test_site.__test__ = False          # a builder of the site's tests, not a test of this repository


def finish(out: dict, state, contract: dict) -> None:
    """On the single page's platform files (full_page.pinned): the other pages stitched, and the server, tests, facts, legal page
    and site record of the whole site. In place."""
    canon = state.canon
    pages, files = canon['pages'], files_of(canon['pages'])
    restitch(out, canon, contract['tokens']['--color-primary'])
    out['app.py'] = R.app_py(files)
    out['tests/test_site.py'] = test_site(files)
    facts = json.loads(out[R.FACTS_JSON])
    facts['pages'] = files
    out[R.FACTS_JSON] = json.dumps(facts, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
    if state.domain is not None and isinstance(out.get(R.PAGE), str):
        name = state.sheet.name or state.route.title
        content = {'name': name, 'title': name, 'description': name, 'direction': state.route.direction,
                   'year': state.route.year}
        try:                                      # what the site collects is read from every page, not the home page's alone
            out.update(LEGAL.files(state.domain, content, legal_text(out, canon), contract, script=state.route.script))
        except (KeyError, ValueError, TypeError) as exc:
            state.record['legal_error'] = f'{type(exc).__name__}: {exc}'[:300]
    manifest = json.loads(out['.omni/project.json'])
    if 'site' in manifest:
        sections = {p.get('id'): [s['id'] for s in p.get('sections') or () if isinstance(s, dict) and s.get('id')]
                    for p in (state.brief or {}).get('pages') or () if isinstance(p, dict)}
        manifest['site']['pages'] = [{'id': pid, 'path': '/' if f == 'index.html' else '/' + f, 'file': 'public/' + f,
                                      'sections': sections.get(pid, [])} for pid, f, _ in pages]
    out['.omni/project.json'] = json.dumps(manifest, ensure_ascii=False, indent=1) + '\n'
    out['README.md'] = (f'# {state.sheet.name or state.route.title}\n\n' + ''.join(
        f'- `public/{f}` -- {label}.\n' for _, f, label in pages) + '- `app.py` -- שרת GET בלבד, שום דבר לא נשמר.\n')


# ---- the gate ----------------------------------------------------------------------------------------------------------------
def _page_findings(f: str, html: str, canon: dict, scripts: dict, files: list[str]) -> list[str]:
    out = FP.page_findings(html, canon, scripts)
    page = FP.parse(html)
    policies = [a.get('content', '') for t, a in page.tags
                if t == 'meta' and a.get('http-equiv', '').lower() == 'content-security-policy']
    if policies != [FP.csp_of(html)] or page.script_before_policy:
        out.append('the page does not carry the platform\'s Content-Security-Policy, once and before every script')
    if canon['wa'] and page.forms and FP.form_code(canon['wa']) not in page.inline_scripts:
        out.append('the page has a form and not the platform\'s script that sends what the visitor typed: end the page with '
                   '</body></html> and leave no comment open')
    headings = sum(1 for t, _ in page.tags if t == 'h1')
    if headings != 1:
        out.append(f'the page has {headings} <h1> headings; a page has exactly one')
    for name, pattern in (('<header data-148-part="header">', _HEADER), ('<footer data-148-part="footer">', _FOOTER),
                          ('<style data-148-shared>', _STYLE)):
        if len(pattern.findall(html)) != 1:
            out.append(f'the page holds {len(pattern.findall(html))} of {name}; it needs exactly one')
    header = _part(_HEADER, html)
    missing = [other for other in files if f'href="{other}"' not in header]
    if header and missing:
        out.append(f'the header has no link to {", ".join(missing)}: the menu links every page of the site')
    return out


def _title(html: str) -> str:
    found = re.search(r'<title\b[^>]*>(.*?)</title>', html, re.I | re.S)
    return ' '.join(found.group(1).split()) if found else ''


def check(repository: dict, canon: dict, platform_pictures: dict | None = None) -> list[str]:
    """full_page.check for a site of several pages."""
    files = files_of(canon['pages'])
    scripts = {p: t for p, t in repository.items() if p.startswith('public/') and p.endswith('.js') and isinstance(t, str)}
    out: list[str] = []
    held = {}
    for f in files:
        html = repository.get('public/' + f)
        if not isinstance(html, str) or not html.strip():
            out.append(f'{f}: public/{f} is missing: the site has this page')
            continue
        held[f] = html
        out += [f'{f}: {x}' for x in _page_findings(f, html, canon, scripts, files)]
    ids = {f: {a.get('id') for _, a in FP.parse(html).tags} for f, html in held.items()}
    titles: dict = {}
    home = held.get('index.html', '')
    for f, html in held.items():
        title = _title(html)
        if not title or title in titles:
            out.append(f'{f}: its title {title[:60]!r} is missing or is the title of {titles.get(title)}')
        titles.setdefault(title, f)
        for name, pattern in (('header', _HEADER), ('footer', _FOOTER), ('shared stylesheet', _STYLE)):
            if _CURRENT.sub('', _part(pattern, html)) != _CURRENT.sub('', _part(pattern, home)):
                out.append(f'{f}: its {name} is not the home page\'s: the site has one')
        for tag, a in FP.parse(html).tags:
            href = a.get('href', '').strip()
            target, _, anchor = href.partition('#')
            target = target.split('?', 1)[0]
            if tag != 'a' or not target or ':' in target or target.startswith('//'):
                continue
            if target not in files and not (target == LEGAL.HREF and canon.get('domain')):
                out.append(f'{f}: the link "{href[:80]}" leads to no page of the site')
            elif anchor and target in ids and anchor not in ids[target]:
                out.append(f'{f}: the link "{href[:80]}" names an anchor {target} does not have')
    for path, text in sorted(repository.items()):
        if path.lower().endswith('.svg') and path.startswith(('assets/', 'public/')) and isinstance(text, str) \
                and path != 'public/148ai-badge.svg':
            out += FP._svg_findings(path, text, canon)
            if (platform_pictures or {}).get(path) != text:
                out.append(f'{path}: a picture drawn by code (an SVG file the page writer made): use the pictures of the '
                           'site, or no picture')
    tags = [(t, a) for html in held.values() for t, a in FP.parse(html).tags]
    for function in FP.functions_of(canon):
        name = function['id']
        if name != 'legal_page' and not any(FP.BINDINGS[name].fits(t, a, canon) for t, a in tags):
            out.append(f'no page gives a way to the function {name!r}: {FP.BINDINGS[name].rule(canon)}')
    planned = {'public/' + f for f in files} | {LEGAL.LEGAL_PAGE}
    others = sorted(p for p in repository if p.lower().endswith(('.html', '.htm')) and p not in planned)
    if others:
        out.append(f'other HTML documents in the repository: {others[:5]}')
    if f'href="{LEGAL.HREF}"' in home and not canon.get('domain'):
        out.append('the page links to legal.html, and this site has no legal page')
    if canon.get('domain'):
        from ..domain_registry import domain_by_slug
        out += LEGAL.findings(repository, domain_by_slug(canon['domain']))
    return out


class SiteClaims(C.ClaimsReader):
    """The model reviewer reads the text of every page as one document; the verdict is of exactly those bytes."""

    def __init__(self, texts_of, customer_of, canon: dict):
        super().__init__(texts_of, customer_of)
        self.canon = canon

    def extend(self, repository, system, user, max_tokens):
        return super().extend({R.PAGE: whole(repository, self.canon)}, system, user, max_tokens)

    def read(self, repository, answer):
        return super().read({R.PAGE: whole(repository, self.canon)}, answer)


# ---- the browser -------------------------------------------------------------------------------------------------------------
def probe_copy(repository: dict, canon: dict, file: str) -> dict:
    """The repository in which "/" is the page `file`, for the single page's probe. Its links to the other pages are
    neutralised there: following them is NAV_PROBE's work, and a link pressed by the probe would leave the page it judges."""
    files = files_of(canon['pages'])
    html = repository['public/' + file]
    for other in files:
        html = html.replace(f'href="{other}"', 'href="#top"')
        html = html.replace(f'href="{other}#', 'href="#')
    return {**repository, R.PAGE: html}


# Runs inside the sandbox; argv[1] = the pages' files, comma separated. A phone: from every page, the header's link to every
# other page is pressed (behind the menu's button when it is closed) and must arrive; no page may scroll sideways.
NAV_PROBE = r'''
import json, os, subprocess, sys, time, urllib.request
FILES = sys.argv[1].split(",")
MARK = %(mark)r
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
srv = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
root = "http://127.0.0.1:%%d/" %% port
for _ in range(60):
    try:
        urllib.request.urlopen(root, timeout=2); break
    except Exception:
        time.sleep(0.5)
FOUND, FOLLOWED = [], []
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="he-IL")
    ctx.set_default_timeout(4000)
    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(root) else route.abort())
    for source in FILES:
        for target in FILES:
            if target == source or len(FOUND) >= 12:
                continue
            page = ctx.new_page()
            page.goto(root + source, wait_until="load", timeout=15000)
            link = page.locator('header a[href="%%s"]' %% target)
            seen = lambda: any(link.nth(i).is_visible() for i in range(link.count()))
            toggles = page.locator("header button[aria-controls][aria-expanded]")
            for i in range(toggles.count()):
                if seen():
                    break
                if toggles.nth(i).is_visible():
                    toggles.nth(i).click()
                    page.wait_for_timeout(600)
            shown = [i for i in range(link.count()) if link.nth(i).is_visible()]
            try:
                if not shown:
                    raise AssertionError("no visible link to it, also after the menu button")
                link.nth(shown[0]).click()
                page.wait_for_url(root + target, timeout=4000)
                if not page.locator("h1").first.is_visible():
                    raise AssertionError("it arrives at a page with no visible heading")
                FOLLOWED.append([source, target])
            except Exception as exc:
                FOUND.append("%%s: on a phone the menu does not lead to %%s (%%s)" %% (source, target, str(exc).splitlines()[0][:100]))
            page.close()
        page = ctx.new_page()
        page.goto(root + source, wait_until="load", timeout=15000)
        for width in (390, 360):
            page.set_viewport_size({"width": width, "height": 844})
            page.wait_for_timeout(200)
            over = page.evaluate("w => document.documentElement.scrollWidth - w", width)
            if over > 1:
                FOUND.append("%%s: on a %%dpx screen the page scrolls sideways by %%dpx" %% (source, width, over))
        page.close()
    browser.close()
srv.terminate()
print(MARK + json.dumps({"findings": FOUND[:12], "followed": FOLLOWED}, ensure_ascii=False), flush=True)
''' % {'mark': NAV_MARK}


def tried(gate, repository: dict, report, run) -> list[str]:
    """FullPageGate.tried for a site: the single page's probe on every page at both widths, then the menu on a phone. A probe
    that cannot run on a passed site is a finding, never a silent pass."""
    from ..verification_verdict import reraise_control
    canon = gate.canon
    files = files_of(canon['pages'])
    findings, why, weak, followed, marks = [], '', [], [], []
    present = [f for f in files if isinstance(repository.get('public/' + f), str)]
    jobs = [(f, viewport) for f in present for viewport in FP.PROBE_VIEWPORTS] + [(None, 'menu')]
    for f, viewport in jobs:
        try:
            if f is None:
                staged, argv = staged_script(repository, 'free_pages_nav', NAV_PROBE, ','.join(present))
                mark = NAV_MARK
            else:
                staged, argv = staged_script(probe_copy(repository, canon, f), 'full_page_probe', FP.PROBE_SCRIPT, viewport)
                mark = FP.PROBE_MARK
            result = run(staged, argv, f'free-pages-{viewport}-{(f or "site").split(".")[0]}', profile=BROWSER_PROFILE)
            line = next(x for x in reversed(str(result.get('stdout', '')).splitlines()) if x.startswith(mark))
            answer = json.loads(line[len(mark):])
            weak += [w for w in answer.get('advice') or () if w not in weak]
            followed += answer.get('followed') or []
            where = f'{f}: at {FP.PROBE_VIEWPORTS[viewport][0]}px: ' if f else ''
            findings += [where + text for text in answer['findings']]
            marks += [where + text for text in answer.get('recorded') or ()]
        except Exception as exc:      # the sandbox or the script, not the page
            reraise_control(exc)      # a cancel, a deadline or a budget stop ends the build
            why = f'{type(exc).__name__}: {str(exc)[:160]}'
            _LOG.warning('SITE_FREE_PAGES_PROBE_NOT_RUN %s %s %s', f, viewport, why)
    gate.weak = weak
    FP.record_emblems(gate.record, marks)
    gate.record['controls'] = {'status': 'NOT_RUN', 'reason': why} if why else \
        {'status': 'RUN', 'findings': len(findings), 'pages': present, 'menu_followed': len(followed)}
    if why and report.passed:
        findings.append(f'the controls of the pages could not be tried in a browser ({why})')
    return findings


# ---- the director's one brief ------------------------------------------------------------------------------------------------
def director_system(system: str, pages) -> str:
    """The /2 brief's instructions with the site's pages in place of "ONE page"."""
    one = '- `pages`: ONE page, id \\"home\\", with its sections'.replace('\\', '')
    start = system.find(one)
    end = system.find('\n', start)
    if start < 0 or end < 0 or 'place: \\"home/<section id>\\"'.replace('\\', '') not in system:
        raise R.SiteRenderDefect('the director\'s instructions no longer hold the lines a multi-page site replaces')
    listed = ', '.join(f'"{pid}" ({label})' for pid, _, label in pages)
    rule = (f'- `pages`: these {len(pages)} pages, exactly, in this order: {listed}; each {{id, job, sections}} with 1 to '
            f'{MAX_SECTIONS_PER_PAGE} sections of its own, each {{id, name, job}}; a section id is used once in the whole site. '
            'One look, one logo and one art_direction for all of them; plan pictures for every page, not only the home page.')
    return (system[:start] + rule + system[end:]).replace('place: "home/<section id>"', 'place: "<page id>/<section id>"')


def director_payload(payload: dict, pages) -> dict:
    out = json.loads(json.dumps(payload))
    one = out['shape']['pages'][0]
    out['shape']['pages'] = [{**one, 'id': pid} for pid, _, _ in pages]
    out['site_pages'] = [{'id': pid, 'label': label} for pid, _, label in pages]
    if 'max_sections' in out:
        out['max_sections'] = MAX_SECTIONS_PER_PAGE * len(pages)
    return out


# ---- the estimate the owner reads before he approves -------------------------------------------------------------------------
# Tokens of ONE extra page, low and high. Assumptions, not measurements: the writer reads the rules and the home page (about
# 30,000 tokens) and writes about 16,000; high adds a second writing, one repair (40,000 in, 8,000 out) and three reviewer looks
# instead of one (12,000 in, 3,000 out each); pictures: none low (the plan stays 20 to 30 per site), three more 2K pictures high.
_WRITE, _REPAIR, _LOOK = (30_000, 16_000), (40_000, 8_000), (12_000, 3_000)
_PICTURE_2K = Decimal('0.0504')          # intelligence/prices.py, the note of the image model's row ("2K $0.0504")
_EXTRA_PICTURES = 3
EXTRA_MINUTES = (3, 6)                   # per page, an estimate: one writing call, two browser widths, the reviewer


def routed_models() -> dict:
    """The models the owner's routing uses for a page (stage_routing.MEASUREMENT_PLAN): who writes it, who repairs it and who
    looks at its pictures."""
    from ..stage_routing import MEASUREMENT_PLAN as plan
    names = {'write': plan['codegen'].first[0], 'repair': plan['repair'].after[0], 'look': plan['review'].image_models[0]}
    return {role: name.removeprefix('anthropic-') for role, name in names.items()}


def extra_page_usd() -> tuple[Decimal, Decimal]:
    """(low, high) model and picture dollars of one extra page, from the price rows in the code. A missing price raises."""
    from ..intelligence import prices
    rows = {}
    for role, model in routed_models().items():
        row = prices.price_at(model)
        if row is None or row.input_per_million is None or row.output_per_million is None:
            raise ValueError(f'no price for {model}: a site\'s estimate is never a guess of zero')
        rows[role] = row

    def call(role, tokens):
        return (tokens[0] * rows[role].input_per_million + tokens[1] * rows[role].output_per_million) / Decimal(1_000_000)
    low = call('write', _WRITE) + call('look', _LOOK)
    high = 2 * call('write', _WRITE) + call('repair', _REPAIR) + 3 * call('look', _LOOK) + _EXTRA_PICTURES * _PICTURE_2K
    return low, high


def estimate_line(pages, lang: str) -> str:
    """The one estimate line of a site of several pages (estimate.line_for): its pages, the whole site's expected dollars and
    minutes, and, until builds are measured, the limits that stop a build."""
    from . import estimate as E
    lg = lang if lang in ('he', 'ar') else 'en'
    low, high = extra_page_usd()
    more = len(pages) - 1
    usd = (E.EXPECTED_USD[0] + more * low, E.EXPECTED_USD[1] + more * high)
    minutes = (E.EXPECTED_MINUTES[0] + more * EXTRA_MINUTES[0], E.EXPECTED_MINUTES[1] + more * EXTRA_MINUTES[1])
    text = {'he': 'האתר: {n} עמודים ({names}). הערכה לכל האתר: {a} עד {b} דולר ו-{c} עד {d} דקות; כל עמוד נוסף הוא {e} עד {f} '
                  'דולר. זו הערכה מהמחירים בקוד ולא מדידה.',
            'en': 'The site: {n} pages ({names}). Estimate for the whole site: {a} to {b} dollars and {c} to {d} minutes; each '
                  'extra page is {e} to {f} dollars. An estimate from the prices in the code, not a measurement.',
            'ar': 'الموقع: {n} صفحات ({names}). تقدير للموقع كله: {a} إلى {b} دولار و{c} إلى {d} دقيقة؛ كل صفحة إضافية {e} إلى '
                  '{f} دولار. هذا تقدير من الأسعار في الكود وليس قياسا.'}
    said = text[lg].format(n=len(pages), names=', '.join(label for _, _, label in pages), a=E._usd(usd[0]), b=E._usd(usd[1]),
                           c=minutes[0], d=minutes[1], e=E._usd(low), f=E._usd(high))
    found = E.estimate()
    if found['basis'] != 'caps':
        return said
    limit = {'he': 'גבול עליון שעוצר בנייה: {u} דולר ו-{m} דקות.', 'en': 'Upper limit that stops a build: {u} dollars and {m} minutes.',
             'ar': 'الحد الأعلى الذي يوقف البناء: {u} دولار و{m} دقيقة.'}
    return said + ' ' + limit[lg].format(u=E._usd(found['usd'][1]), m=found['minutes'][1])
