"""A content site built as one whole page by the developer model, for the OWNER's account only.

The library route (site_content) renders every content site from one section library. Here, where that route would have
taken the build, the code builder writes the page itself (OMNI_SITE_FULL_PAGE=off|owner, default off; the crew's
director and reviewer are required, site_content.full_page_on). What the platform keeps:

  * the server, its tests and the manifest are the library's own GET-only ones (render.APP_PY, TEST_SITE,
    project_json), written over whatever the model wrote, after every generation and repair (FullPageTransform);
  * the legal page is the platform's (legal.files), from the rendered home page;
  * gate-FULL_PAGE (check()) judges the page against the customer's own words: Hebrew and right to left, a mobile
    viewport, text that exists without JavaScript, every text a visitor or a search engine reads held to the library's own
    copy validator (validate._text_problems: invented numbers, counts, claims, quotations, facts), forms only as a GET to
    the customer's WhatsApp, no script that loads, sends, opens or navigates, and no external resource but Google Fonts.
    The visual rules of VISUAL_ENFORCED block on this route only;
  * the platform writes a Content-Security-Policy into the page (inline scripts by hash, forms only to wa.me), so the
    browser refuses what a static rule cannot see.

The manifest says site_route 'full_page/1'; a modification of such a version applies the same gate, and the platform's
files are rewritten from the approved change (guard_modification).
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urlparse

from . import legal as LEGAL
from . import numbers as N

_LOG = logging.getLogger(__name__)
REASON = 'owner_full_page'
MANIFEST_ROUTE = 'full_page/1'
CANON_JSON = 'content/full_page.json'
# publishing asks for the content-site marker (site_publish.snapshot.MARKER); this route has no content document
MARKER_TEXT = json.dumps({'site_route': MANIFEST_ROUTE}) + '\n'
REQUIREMENT = 'FULL-PAGE-RULES'
GATE_ID = 'gate-FULL_PAGE'
# blocking on this route whatever OMNI_VISUAL_QA_ENFORCE says (visual_qa.RULES); every other build is as it was
VISUAL_ENFORCED = frozenset({'no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'float_overlap',
                             'unlabelled_field', 'unnamed_control', 'rtl_mismatch'})
MIN_HEBREW_LETTERS = 100
GOOGLE_FONT_HOSTS = ('fonts.googleapis.com', 'fonts.gstatic.com')
MAX_FINDINGS = 20

_HEBREW = re.compile(r'[א-ת]')
_EMAIL = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
_IMAGE_NAME = re.compile(r'\.(?:png|jpe?g|webp|gif|svg)$', re.I)
# the page's scripts neither load, send, open nor navigate anything. The CSP (csp_of) is what stops the browser; these
# name the same thing to the developer, and catch navigation, which a CSP does not stop
_SCRIPT_RULES = tuple(re.compile(p) for p in (
    r'\bfetch\s*\(|\bXMLHttpRequest\b|\bsendBeacon\b|\bWebSocket\b|\bEventSource\b|\beval\s*\(|\bnew\s+Function\b|'
    r'\bFunction\s*\(\s*["\'`]',
    r'(?<![\w.$-])import\b',                                             # static and dynamic imports
    r'\.\s*(?:action|formAction|src|srcset|href)\s*=(?!=)',
    r'setAttribute(?:NS)?\s*\([^)]*?["\'`](?:action|formaction|src|srcset|href)["\'`]',
    r'\[\s*["\'`](?:action|formAction|src|href)["\'`]\s*\]',
    r'\bwindow\s*\.\s*open\b|(?<![\w.$])open\s*\(',
    r'\b(?:window|self|globalThis|top|parent|document|navigator)\s*\[',
    r'\blocation\s*(?:=(?!=)|\.\s*(?:href\s*=(?!=)|assign\b|replace\b))',
    r'\bnew\s+Image\b|createElement\s*\(\s*["\'`](?:script|iframe|frame|img|form|link|object|embed|meta|base)\b',
    r'\bdocument\s*\.\s*write',
))
_CSS_URL = re.compile(r'(?:url\(\s*|@import\s+|image-set\(\s*)["\']?\s*((?:https?:)?//[^"\')\s;]+)', re.I)
_CSS_ESCAPED_URL = re.compile(r'url\([^)]*\\', re.I)
_CSS_CONTENT = re.compile(r'content\s*:\s*["\']([^"\']*)["\']')
_JS_TEXT = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`')
_SAYS = re.compile(r'[א-ת%₪★]')
_ENUMERATOR = re.compile(r'^\s*(?:0[1-9]|[1-9][.)])\s*$')       # a list's own numbering, alone in its element
_MONEY = re.compile(r'(?:₪|\$|€)\s*\d[\d,.]*|\d[\d,.]*\s*(?:₪|\$|€|ש["״]ח|שקלים|שקל)')
_PHONE = re.compile(r'\+?\d[\d \-]{6,15}\d')
_TIMES = re.compile(r'\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}')
_HTML_TAG = re.compile(r'<html\b([^>]*)>', re.I)
_HEAD_TAG = re.compile(r'<head\b[^>]*>', re.I)
_META_TAG = re.compile(r'<meta\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>\n?', re.I)
_LANG_DIR = re.compile(r'\s+(?:lang|dir)\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', re.I)


# ---- what the customer wrote -----------------------------------------------------------------------------------------
def canon_of(prompt: str, *, wa: str | None, year: str, domain: str | None, changes=()) -> dict:
    """What the page may state: the approved request, every change request approved since, and the platform's own values."""
    return {'prompt': prompt, 'changes': list(changes), 'wa': wa, 'year': year, 'domain': domain}


@functools.lru_cache(maxsize=32)
def _sheet(prompt: str, changes: tuple):
    """The library's fact sheet of the request, widened by the facts of the approved changes."""
    from . import facts as Fx
    sheet = Fx.fact_sheet(prompt)
    if not changes:
        return sheet, ()
    said = '\n'.join(changes)
    new = Fx.fact_sheet(said)
    extra = tuple(new.spans()) + tuple(m.group(0).strip() for m in _MONEY.finditer(said))
    return replace(sheet, customer=sheet.customer + '\n' + said, numbers=sheet.numbers + new.numbers,
                   prices=sheet.prices + new.prices, whatsapp=new.whatsapp or sheet.whatsapp,
                   email=new.email or sheet.email, address=new.address or sheet.address,
                   phones=sheet.phones + new.phones), extra


def sheet_of(canon: dict):
    return _sheet(canon['prompt'], tuple(canon.get('changes') or ()))


def wa_url(sheet) -> str | None:
    from .. import section_library as L
    return L.wa(sheet.whatsapp) if sheet.whatsapp else None


# ---- the page --------------------------------------------------------------------------------------------------------
_INLINE = frozenset({'abbr', 'b', 'bdi', 'bdo', 'cite', 'code', 'em', 'font', 'i', 'kbd', 'mark', 's', 'small', 'span',
                     'strong', 'sub', 'sup', 'time', 'u', 'var'})       # split nothing: <b>9</b><b>8</b>% is one number
_NOT_SAID = frozenset({'class', 'id', 'name', 'href', 'src', 'srcset', 'style', 'for', 'type', 'rel', 'action',
                       'data-wa'})                # the addresses: each is judged by its own rule below


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.visible: list[str] = []            # the body's text, one entry per block
        self.places: list[tuple[int, bool]] = []    # per entry of visible: its <section>, and whether it is a list item
        self.items: dict[int, list[int]] = {}   # per section: the sizes of its lists, then its <h3> count
        self.headed: dict[int, int] = {}
        self._sections, self._section = [0], 0
        self._lists: list[list[int]] = []
        self._li = 0
        self.said: list[str] = []               # everything else a visitor or a search engine reads
        self.scripts: list[str] = []
        self.inline_scripts: list[str] = []     # the text of every <script> with no src, as the browser hashes it
        self.data_blocks: list[str] = []        # application/ld+json
        self.styles: list[str] = []
        self.forms: list[dict] = []
        self.quoted: list[str] = []             # <blockquote> and <q>
        self.broken: list[str] = []
        self.script_before_policy = False
        self._policy = False
        self._inside: list[str] = []
        self._body = False
        self._form = None
        self._svg = 0
        self._block: list[str] = []
        self._quote: list[str] | None = None

    def _flush(self):
        text = ''.join(self._block).strip()
        self._block = []
        if text:
            self.visible.append(text)
            self.places.append((self._sections[-1], self._li > 0))

    def handle_starttag(self, tag, attrs):
        if len({k.lower() for k, _ in attrs}) != len(attrs):
            self.broken.append(f'a <{tag}> element repeats an attribute')
        a = {k.lower(): (v or '') for k, v in attrs}
        self.tags.append((tag, a))
        self._body = self._body or tag == 'body'
        if tag not in _INLINE:
            if tag == 'a':
                self._block.append(' ')
            else:
                self._flush()
        if tag == 'section':
            self._section += 1
            self._sections.append(self._section)
        elif tag in ('ul', 'ol'):
            self._lists.append([0])
        elif tag == 'li':
            self._li += 1
            if self._lists:
                self._lists[-1][0] += 1
        elif tag == 'h3':
            self.headed[self._sections[-1]] = self.headed.get(self._sections[-1], 0) + 1
        if tag == 'svg':
            self._svg += 1
        elif self._svg and tag in ('script', 'foreignobject'):
            self.broken.append(f'a <{tag}> inside an <svg>')
        if tag == 'meta':
            if a.get('http-equiv', '').lower() == 'content-security-policy':
                self._policy = True
            elif a.get('name', '').lower() not in ('viewport', 'theme-color', 'color-scheme') and a.get('content'):
                self.said.append(a['content'])
        else:
            self.said.extend(v for k, v in a.items() if v and k not in _NOT_SAID and not k.startswith('on')
                             and (_SAYS.search(v) or k.startswith('data-') or k in ('alt', 'title', 'aria-label',
                                                                                     'placeholder', 'value')))
        self.scripts.extend(v for k, v in a.items() if k.startswith('on'))
        if any(k.startswith('on') for k in a):
            self.broken.append(f'a <{tag}> has an inline event handler: write it in the <script> with addEventListener')
        if a.get('style'):
            self.styles.append(a['style'])
        if tag == 'form':
            self._form = {'attrs': a, 'names': []}
            self.forms.append(self._form)
        if tag in ('input', 'select', 'textarea', 'button') and a.get('name') and self._form is not None:
            self._form['names'].append(a['name'])
        if tag in ('blockquote', 'q'):
            self._quote = []
        if tag == 'script':
            self.script_before_policy = self.script_before_policy or not self._policy
            self._inside.append('data' if a.get('type', '').lower() == 'application/ld+json' else
                                'src' if 'src' in a else 'script')
            self._script: list[str] = []
        elif tag in ('style', 'noscript', 'template', 'title'):
            self._inside.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == 'svg':
            self._svg -= 1
        if self._inside and self._inside[-1] == tag:
            self._inside.pop()

    def handle_endtag(self, tag):
        if tag not in _INLINE and tag != 'a':
            self._flush()
        if tag == 'section' and len(self._sections) > 1:
            self._sections.pop()
        elif tag in ('ul', 'ol') and self._lists:
            self.items.setdefault(self._sections[-1], []).append(self._lists.pop()[0])
        elif tag == 'li' and self._li:
            self._li -= 1
        if tag == 'svg' and self._svg:
            self._svg -= 1
        if tag == 'script' and self._inside and self._inside[-1] in ('script', 'data', 'src'):
            kind, text = self._inside.pop(), ''.join(self._script)
            if kind == 'data':
                self.data_blocks.append(text)
            elif kind == 'script':
                self.inline_scripts.append(text)
                self.scripts.append(text)
        elif self._inside and self._inside[-1] == tag:
            self._inside.pop()
        if tag == 'form':
            self._form = None
        if tag in ('blockquote', 'q') and self._quote is not None:
            self.quoted.append(' '.join(''.join(self._quote).split()))
            self._quote = None

    def handle_data(self, data):
        inside = self._inside[-1] if self._inside else None
        if inside in ('script', 'data', 'src'):
            self._script.append(data)
        elif inside == 'style':
            self.styles.append(data)
            self.said.extend(_CSS_CONTENT.findall(data))
        elif inside is not None or not self._body:
            self.said.append(data)
        else:
            self._block.append(data)
            if self._quote is not None:
                self._quote.append(data)


def parse(html: str) -> _Page:
    page = _Page()
    page.feed(html.replace('\r\n', '\n').replace('\r', '\n'))
    page.close()
    page._flush()
    return page


def csp_of(html: str) -> str:
    """The page's Content-Security-Policy: its own inline scripts by hash, styles inline or Google Fonts, pictures from
    the product, forms to wa.me only, nothing else from anywhere. 'self' is what the fixed server serves (and what the
    workspace's preview inspector is)."""
    hashes = ["'sha256-" + base64.b64encode(hashlib.sha256(t.encode('utf-8')).digest()).decode('ascii') + "'"
              for t in parse(html).inline_scripts]
    return ("default-src 'none'; script-src " + ' '.join(["'self'", *dict.fromkeys(hashes)]) + "; "
            "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com data:; "
            "img-src 'self' data:; connect-src 'none'; media-src 'none'; frame-src 'none'; object-src 'none'; "
            # wa.me answers a form with a redirect to api.whatsapp.com, and form-action holds for the redirect too
            "base-uri 'none'; form-action https://wa.me https://api.whatsapp.com")


def _with_csp(html: str) -> str:
    """The page with the platform's policy, and only it, first in the head."""
    html = html.replace('\r\n', '\n').replace('\r', '\n')
    html = _META_TAG.sub(lambda m: '' if 'content-security-policy' in m.group(0).lower() else m.group(0), html)
    meta = f'\n<meta http-equiv="Content-Security-Policy" content="{csp_of(html)}">\n'
    for pattern in (_HEAD_TAG, _HTML_TAG):
        found = pattern.search(html)
        if found:
            return html[:found.end()] + meta + html[found.end():].removeprefix('\n')
    return meta + html


# ---- what the page says ----------------------------------------------------------------------------------------------
def _digits_phone(text: str) -> str | None:
    from .. import fact_canon as F
    try:
        parsed = F.parse_phone(text.strip())
    except ValueError:
        return None
    return getattr(parsed, 'e164', None)


def _masked(text: str, canon: dict) -> str:
    """The text with the customer's own facts and the platform's own year taken out: what is left is copy."""
    sheet, extra = sheet_of(canon)
    values = [*sheet.spans(), *extra, *(sheet.name_candidates or ()), sheet.name or '']
    for span in list(values):
        values += [part.strip() for part in span.split(',') if len(part.strip()) > 6]
        values += _TIMES.findall(span)
    out = ' '.join(text.split())
    for value in sorted({' '.join(v.split()) for v in values if v}, key=len, reverse=True):
        out = re.sub(rf'(?<![\d,.]){re.escape(value)}(?![\d]|[,.]\d)', ' ', out)
    ours = {e['e164'] for e in sheet.phones}
    out = _PHONE.sub(lambda m: ' ' if _digits_phone(m.group(0)) in ours else m.group(0), out)
    year = re.escape(canon['year'])
    return re.sub(rf'©\s*{year}|{year}\s*©', ' ', out)


def _claims(texts, canon: dict, implied: frozenset = frozenset()) -> list[str]:
    """Each text against the library's own copy validator (validate._text_problems), claims blocking."""
    from . import validate as V
    sheet, _ = sheet_of(canon)
    out: list[str] = []
    for text in texts:
        if _ENUMERATOR.match(text):
            continue
        for problem in V._text_problems('page', _masked(text, canon), sheet, 'block', implied=implied):
            if problem.code != 'NOT_HEBREW':
                out.append(f'the page says {" ".join(text.split())[:80]!r}: {problem.why} ({problem.code})')
    return out


_STEP = re.compile(r'(שלב\s*)(\d{1,2})(?![\d,.%])')


_STEP_WORD = re.compile(r'ה?(?:שלבים|שלב|צעדים|צעד)')


def _counted_steps(text: str, counts: frozenset) -> frozenset:
    """The counts the text says of steps and of nothing else: "שלושה שלבים", never "3 שנות ותק" or "30%"."""
    said: dict = {}
    for m in N.mentions(text):
        if m.value in counts:
            said.setdefault(m.value, []).append(bool(m.after) and _STEP_WORD.fullmatch(m.after[0]) is not None)
    return frozenset(value for value, steps in said.items() if all(steps))


def _section_claims(page: _Page, canon: dict) -> list[str]:
    """The body's text, section by section, with what the library route takes as said by the page itself
    (validate._implied), narrowed to steps: the number of a section's own items before a step word, outside the items,
    and its steps' numbering 1..k."""
    out: list[str] = []
    for section in dict.fromkeys(s for s, _ in page.places):
        blocks = [(text, item) for text, (s, item) in zip(page.visible, page.places) if s == section]
        numbers = {int(m.group(2)) for text, _ in blocks for m in _STEP.finditer(text)}
        steps = len(numbers) if numbers == set(range(1, len(numbers) + 1)) else 0
        counts = frozenset(str(n) for n in [*page.items.get(section, ()), page.headed.get(section, 0), steps] if n > 1)
        for text, item in blocks:
            if steps > 1:
                text = _STEP.sub(r'\1', text)
            out += _claims([text], canon, frozenset() if item else _counted_steps(text, counts))
    return out


def _data_values(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if not str(k).startswith('@'):
                yield from _data_values(v)
    elif isinstance(value, list):
        for v in value:
            yield from _data_values(v)
    elif isinstance(value, str) and re.match(r'https?://schema\.org', value):
        return
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def _external(url: str) -> bool:
    return url.strip().lower().startswith(('http:', 'https:', '//', 'data:'))


def _host(url: str) -> str:
    return (urlparse(url.strip()).hostname or '').lower()


def _served(url: str) -> bool:
    from .render import APP_PY
    name = url.split('?', 1)[0].lstrip('./').removeprefix('assets/')
    return url.lstrip('./').startswith('assets/') and f'"{name}"' in APP_PY


def page_findings(html: str, canon: dict, scripts: dict | None = None) -> list[str]:
    """What is wrong with the page, as sentences; [] is a pass. `scripts`: {path: text} of the page's own script files."""
    from .legal import FORM_FIELDS
    page = parse(html)
    out: list[str] = list(page.broken)
    sheet, _ = sheet_of(canon)
    said_by_customer = ' '.join(sheet.customer.split())
    root = next((a for t, a in page.tags if t == 'html'), {})
    if root.get('lang') != 'he' or root.get('dir') != 'rtl':
        out.append('the page is not <html lang="he" dir="rtl">')
    if not any(t == 'meta' and a.get('name', '').lower() == 'viewport' and 'width=device-width' in a.get('content', '')
               for t, a in page.tags):
        out.append('the page has no <meta name="viewport" content="width=device-width, initial-scale=1">')
    letters = len(_HEBREW.findall(' '.join(page.visible)))
    if letters < MIN_HEBREW_LETTERS:
        out.append(f'the body holds {letters} Hebrew letters of text without JavaScript; the content must be in the HTML, '
                   f'not written by a script (at least {MIN_HEBREW_LETTERS})')
    texts = list(page.said)
    out += _section_claims(page, canon)
    for block in page.data_blocks:
        try:
            texts += list(_data_values(json.loads(block)))
        except ValueError:
            out.append('a <script type="application/ld+json"> block is not JSON')
    for code in [*page.scripts, *(scripts or {}).values()]:
        texts += [t for found in _JS_TEXT.findall(code) for t in found if _SAYS.search(t) and '<' not in t]
    out += _claims(dict.fromkeys(texts), canon)
    for quote in page.quoted:
        if quote and quote not in said_by_customer:
            out.append(f'a quotation the customer did not write: {quote[:80]!r}')
    everything = '\n'.join([html, *(scripts or {}).values()])
    for mail in sorted({m.lower() for m in _EMAIL.findall(everything)}):
        if mail not in said_by_customer.lower() and not _IMAGE_NAME.search(mail):
            out.append(f'the page holds the e-mail {mail}, which is not in the request')
    for form in page.forms:
        a = form['attrs']
        if canon['wa'] is None:
            out.append('the page has a form, and the customer gave no WhatsApp number to hand it to')
            continue
        if a.get('method', 'get').lower() != 'get' or a.get('action') != canon['wa'] or a.get('data-wa') != canon['wa']:
            out.append(f'a form must be method="get" action="{canon["wa"]}" data-wa="{canon["wa"]}"')
        unknown = sorted(set(form['names']) - set(FORM_FIELDS))
        if unknown:
            out.append(f'the form sends fields {unknown}; only {sorted(FORM_FIELDS)} are allowed')
    phones = {e['e164'] for e in sheet.phones}
    for tag, a in page.tags:
        if tag in ('iframe', 'frame', 'object', 'embed', 'base'):
            out.append(f'the page has a <{tag}> element')
        kind = a.get('http-equiv', '').lower()
        if tag == 'meta' and kind == 'refresh':
            out.append('the page redirects itself (meta refresh)')
        elif tag == 'meta' and kind and kind != 'content-security-policy':
            out.append(f'a <meta http-equiv="{kind}">')
        if a.get('formaction') or a.get('form'):
            out.append(f'a <{tag}> overrides where a form is sent (formaction or form attribute)')
        if 'ping' in a:
            out.append(f'a <{tag}> has a ping attribute')
        for key in ('href', 'src', 'action', 'formaction', 'xlink:href', 'srcset', 'imagesrcset', 'poster', 'data',
                    'background'):
            url = a.get(key, '')
            if not url:
                continue
            flat = re.sub(r'[\x00-\x20]', '', url).lower()
            if flat.startswith('javascript:'):
                out.append(f'a javascript: URL in <{tag} {key}>')
            if _host(url) == 'wa.me' and urlparse(url).path != urlparse(canon['wa'] or '').path:
                out.append(f'a WhatsApp link to a number the customer did not give: {url[:80]}')
            if key == 'href' and flat.startswith('tel:') and _digits_phone(url.strip()[4:]) not in phones:
                out.append(f'a tel: link to a number the customer did not give: {url[:40]}')
            if tag in ('a', 'area') and key == 'href':
                if (re.match(r'[a-z][a-z0-9+.-]*:|//', flat) and not flat.startswith(('tel:', 'mailto:'))
                        and _host(url) != 'wa.me' and url.strip() not in said_by_customer):
                    out.append(f'a link to an address the customer did not give: {url[:80]}')
            elif tag != 'link' and key not in ('action', 'formaction'):
                parts = url.split(',') if key.endswith('srcset') else [url]
                if any(_external(u) and not u.strip().lower().startswith('data:') for u in parts):
                    out.append(f'<{tag} {key}> loads from outside: {url[:80]}')
        if tag == 'script' and a.get('src'):
            if _external(a['src']):
                out.append(f'an external script: {a["src"][:80]}')
            elif not _served(a['src']):
                out.append(f'the fixed server does not serve the script {a["src"][:80]}; write it inside the page')
        if tag == 'link' and a.get('href') and a.get('rel', '').lower() != 'canonical':
            href = a['href']
            if _external(href) and not href.lower().startswith('data:') and _host(href) not in GOOGLE_FONT_HOSTS:
                out.append(f'an external style, font or preload that is not Google Fonts: {href[:80]}')
            elif not _external(href) and 'stylesheet' in a.get('rel', '').lower() and not _served(href):
                out.append(f'the fixed server does not serve the stylesheet {href[:80]}; write it inside the page')
    for css in page.styles:
        for url in _CSS_URL.findall(css):
            if _host(url) not in GOOGLE_FONT_HOSTS:
                out.append(f'the styles load {url[:80]}; only Google Fonts may be loaded from outside')
        if _CSS_ESCAPED_URL.search(css):
            out.append('a url() in the styles holds a backslash escape')
    for code in [*page.scripts, *(scripts or {}).values()]:
        for rule in _SCRIPT_RULES:
            found = rule.search(code)
            if found:
                out.append(f'a script uses {found.group(0).strip()!r}: the page loads, sends, opens and evaluates nothing')
    return list(dict.fromkeys(out))


def _svg_findings(path: str, text: str, canon: dict) -> list[str]:
    page = parse(text)
    out = [f'{path}: {b}' for b in page.broken]
    words = []
    for tag, a in page.tags:
        if tag in ('script', 'foreignobject', 'image', 'iframe'):
            out.append(f'{path}: a <{tag}> element')
        for key in ('href', 'xlink:href', 'src'):
            if a.get(key) and not a[key].startswith('#'):
                out.append(f'{path}: <{tag} {key}> points outside the file')
    words = [*page.visible, *page.said]
    words += [t for t in re.findall(r'>([^<>]+)<', text) if t.strip()]
    return out + [f'{path}: {f}' for f in _claims(dict.fromkeys(w.strip() for w in words if w.strip()), canon)]


def check(repository: dict, canon: dict) -> list[str]:
    from .render import PAGE
    html = repository.get(PAGE)
    if not isinstance(html, str) or not html.strip():
        return [f'{PAGE} is missing: the whole site is that one page']
    scripts = {p: t for p, t in repository.items() if p.startswith('public/') and p.endswith('.js') and isinstance(t, str)}
    out = page_findings(html, canon, scripts)
    page = parse(html)
    policies = [a.get('content', '') for t, a in page.tags
                if t == 'meta' and a.get('http-equiv', '').lower() == 'content-security-policy']
    if policies != [csp_of(html)] or page.script_before_policy:
        out.append('the page does not carry the platform\'s Content-Security-Policy, once and before every script')
    for path, text in sorted(repository.items()):
        if path.lower().endswith('.svg') and path.startswith(('assets/', 'public/')) and isinstance(text, str) \
                and path != 'public/148ai-badge.svg':
            out += _svg_findings(path, text, canon)
    others = sorted(p for p in repository if p.lower().endswith(('.html', '.htm')) and p not in (PAGE, LEGAL.LEGAL_PAGE))
    if others:
        out.append(f'other HTML documents in the repository: {others[:5]}')
    if 'href="legal.html"' in html and not canon.get('domain'):
        out.append('the page links to legal.html, and this site has no legal page')
    if canon.get('domain'):
        from ..domain_registry import domain_by_slug
        out += LEGAL.findings(repository, domain_by_slug(canon['domain']))
    return out


# ---- the platform's files --------------------------------------------------------------------------------------------
@dataclass
class State:
    prompt: str
    route: object
    sheet: object
    domain: dict | None
    order_names: list
    canon: dict
    spec: object = None
    record: dict = field(default_factory=lambda: {'schema': MANIFEST_ROUTE, 'rounds': 0, 'findings': []})


def _models_own(path: str) -> bool:
    """A file of the model's that the platform's server, tests and manifest replace."""
    name = path.rsplit('/', 1)[-1]
    return (path.endswith('.py') or path.startswith('tests/') or name == 'Dockerfile'
            or re.fullmatch(r'requirements[\w.-]*\.txt|package(?:-lock)?\.json', name) is not None)


def _root_tag(html: str) -> str:
    return _HTML_TAG.sub(lambda m: f'<html lang="he" dir="rtl"{_LANG_DIR.sub("", m.group(1)).rstrip()}>', html, count=1)


def _link_legal(html: str) -> str:
    if f'href="{LEGAL.HREF}"' in html:
        return html
    link = f'<p class="legal-link"><a href="{LEGAL.HREF}">מידע משפטי ופרטיות</a></p>'
    for closing in ('</footer>', '</body>'):
        head, found, tail = html.rpartition(closing)
        if found:
            return head + link + closing + tail
    return html + link


def _legal_inputs(state: State, contract: dict) -> dict:
    """What the legal page is written from besides the page itself, kept for a change that must write it again."""
    return {'name': state.sheet.name or state.route.title, 'direction': state.route.direction, 'script': state.route.script,
            'contract': contract}


def pinned(repository: dict, state: State, contract: dict) -> dict:
    """The repository with the platform's server, tests, manifest, facts and legal page in place of the model's."""
    from . import render as R
    if state.spec is None:
        raise R.SiteRenderDefect('the full page files cannot be written: the build has no spec yet')
    out = {p: t for p, t in repository.items() if not _models_own(p) and p not in (LEGAL.LEGAL_PAGE, LEGAL.LEGAL_JSON)}
    route, sheet = state.route, state.sheet
    html = out.get(R.PAGE)
    if isinstance(html, str):
        html = _root_tag(html)
        value = contract['tokens']['--color-primary']     # the same declaration, however the developer spaced it
        html = re.sub(rf'--color-primary\s*:\s*{re.escape(value)}', lambda m: f'--color-primary: {value}', html, flags=re.I)
        if state.domain is not None:
            html = _link_legal(html)
            name = sheet.name or route.title
            content = {'name': name, 'title': name, 'description': name, 'direction': route.direction, 'year': route.year}
            try:
                out.update(LEGAL.files(state.domain, content, html, contract, script=route.script))
                state.record.pop('legal_error', None)
            except (KeyError, ValueError, TypeError) as exc:     # a form with foreign fields: the gate then reports it
                state.record['legal_error'] = f'{type(exc).__name__}: {exc}'[:300]
                _LOG.warning('SITE_FULL_PAGE_LEGAL_REFUSED %s', state.record['legal_error'])
        out[R.PAGE] = _with_csp(html)
    ids = [a.id for a in state.spec.acceptance]
    manifest = json.loads(R.project_json(sheet, ids, contract))
    manifest['site_route'] = MANIFEST_ROUTE
    token = f"--color-primary: {contract['tokens']['--color-primary']}"
    # the library's plan expects each fact as the library's own markup writes it ('250\xa0₪'); a page written freely is held
    # to the facts by the fixed tests on its visible text (render.TEST_SITE), so the plan asks for the colour token only
    for step in manifest['web_saas_acceptance']['personas'][0]['steps']:
        if step['id'] == 'S1':
            step['expect_text_contains'] = [token]
    out.update({'app.py': R.APP_PY, 'tests/test_site.py': R.TEST_SITE, R.SITE_JSON: MARKER_TEXT,
                R.FACTS_JSON: R.facts_json(sheet, ids, contract, state.order_names),
                '.omni/project.json': json.dumps(manifest, ensure_ascii=False, indent=1) + '\n',
                CANON_JSON: json.dumps({**state.canon, 'legal_inputs': _legal_inputs(state, contract)}, ensure_ascii=False,
                                       indent=1, sort_keys=True) + '\n',
                'README.md': f'# {sheet.name or route.title}\n\n- `public/index.html` -- העמוד.\n'
                             '- `app.py` -- שרת GET בלבד, שום דבר לא נשמר.\n'})
    return out


class FullPageTransform:
    """Runs the transforms already installed, then writes the platform's files; keeps their attributes (redact_text)."""

    def __init__(self, inner, core):
        self._inner, self._core = inner, core

    def __call__(self, repository):
        repository = self._inner(repository) if self._inner is not None else repository
        state = self._core.full_page
        out = pinned(repository, state, getattr(self._core, 'design_contract', None) or state.route.contract)
        if LEGAL.LEGAL_PAGE in out:         # the review and the gate: this text is the platform's, a changed one is a finding
            self._core.site_legal_written[LEGAL.LEGAL_PAGE] = hashlib.sha256(out[LEGAL.LEGAL_PAGE].encode('utf-8')).hexdigest()
        return out

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


def pin(core, spec) -> None:
    """Outermost, so no later transform changes a platform file: called when the build's loop starts (the architect) and on
    a resume, after every install."""
    core.full_page.spec = spec
    if not isinstance(getattr(core, 'repository_transform', None), FullPageTransform):
        core.repository_transform = FullPageTransform(getattr(core, 'repository_transform', None), core)


# ---- the agents ------------------------------------------------------------------------------------------------------
def rules_text(state: State) -> str:
    """What the developer is told (the spec's FULL-PAGE-RULES requirement)."""
    sheet, canon = state.sheet, state.canon
    lines = [
        'This product is ONE web page. Write ONLY public/index.html (and, if needed, SVG files under assets/). The platform '
        'writes app.py, tests, .omni/project.json and the legal page itself and discards any you write.',
        'The page starts <html lang="he" dir="rtl">, has <meta name="viewport" content="width=device-width, initial-scale=1">, '
        'and all its CSS and JavaScript inside it. All content is in the HTML itself and reads without JavaScript. Design it '
        'for a 390px phone first; nothing scrolls sideways; a floating button never covers a control or text.',
        'Design the page yourself for this business: layout, typography, motion and ornament are yours. Use the design '
        'contract colours, and declare them in :root exactly as "--color-primary: <value>".',
        'External resources: Google Fonts only. No iframe, fetch, XHR, sendBeacon, WebSocket, eval or javascript: URL.',
        'A time range is wrapped in <bdi dir="ltr">, or right to left shows it reversed. Every phone number shown is a tel: '
        'link in the international form (+972...).',
        'State no number, price, percentage, year or count the customer did not write, and no e-mail they did not give. '
        'No testimonials, ratings or statistics of your own.',
        'Show each of these exactly as written: ' + ' | '.join(sheet.spans()),
        'Every control has a visible label or aria-label.',
    ]
    if state.order_names:
        lines.append('Inside <main>, these section headings appear exactly and in this order: ' + ' | '.join(state.order_names))
    if canon['wa']:
        lines.append(f'A contact form, if any, is <form method="get" action="{canon["wa"]}" data-wa="{canon["wa"]}"> with '
                     f'fields named only from: {", ".join(LEGAL.FORM_FIELDS)} ({" / ".join(LEGAL.FORM_FIELDS.values())}).')
    else:
        lines.append('The customer gave no WhatsApp number: the page has no form.')
    if state.domain is not None:
        lines.append(f'The footer links to <a href="{LEGAL.HREF}">מידע משפטי ופרטיות</a>.')
    return '\n'.join(lines)


class FullPageArchitect:
    """The content-only floor the library route uses (ProductArchitect._content_only_spec), so the manifest's plan claims
    only what a GET-only page can show; no model call. The crew's director wraps it (crew_stage)."""

    def __init__(self, core):
        self.core = core

    def create_spec(self, prompt, *args, **kwargs):
        from ..product_architect import ProductArchitect
        from ..product_spec import ProductSpec
        data = ProductArchitect._content_only_spec(prompt, self.core.full_page.route.title).to_dict()
        data['requirements'].append({'id': REQUIREMENT, 'kind': 'quality', 'mandatory': False,
                                     'text': rules_text(self.core.full_page)})
        spec = ProductSpec.from_dict(data)
        pin(self.core, spec)
        return spec


class FullPageGenerator:
    """The developer, unchanged; it only records the final spec (with every wrapper's criteria) for the manifest."""

    def __init__(self, inner, core):
        self._inner, self._core = inner, core

    def generate(self, spec):
        self._core.full_page.spec = spec
        return self._inner.generate(spec)

    def __getattr__(self, item):
        return getattr(self._inner, item)


class FullPageGate:
    """Around the whole chain: the page's own rules, every round, whatever the chain said (they read the repository only).
    `frozen` is {path: texts it may hold} for the platform's files of a change."""

    def __init__(self, inner, canon: dict, record: dict, frozen=None, platform_files=None):
        self._inner, self.canon, self.record = inner, canon, record
        self.frozen, self.platform_files = frozen, platform_files

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        allowed = self.frozen(repository, spec) if self.frozen is not None else {}
        findings = [f'{p} is written by the platform and was changed' for p, texts in sorted(allowed.items())
                    if repository.get(p) not in texts]
        findings += check(repository, self.canon)
        self.record['rounds'] = self.record.get('rounds', 0) + 1
        self.record['findings'] = findings[:MAX_FINDINGS]
        if not findings:
            return report
        _LOG.warning('SITE_FULL_PAGE_GATE findings=%s first=%s', len(findings), findings[0][:200])
        failures = tuple(AcceptanceFailure(GATE_ID, f, 'change public/index.html') for f in findings[:MAX_FINDINGS])
        return replace(report, passed=False, failures=tuple(report.failures) + failures)


def _enforce_visual(executor) -> bool:
    from ..behavior_acceptance import find_in_chain
    from ..visual_qa import VisualQAExecutor
    visual = find_in_chain(executor, VisualQAExecutor)
    if visual is None:
        _LOG.warning('SITE_FULL_PAGE_NO_VISUAL_QA the chain has no visual check: its rules are not enforced')
        return False
    visual.extra_enforce = VISUAL_ENFORCED
    return True


def install(engine, *, prompt: str, route) -> State:
    """On the owner's full-page build (route reason REASON), before the crew wraps the architect."""
    from ..behavior_acceptance import find_in_chain
    from ..domain_registry import domain_by_slug
    from ..product_review import ProductReviewExecutor
    from . import facts as Fx
    core = getattr(engine, 'core', engine)
    sheet = Fx.fact_sheet(prompt)
    domain = domain_by_slug(route.domain) if route.domain else None
    names = [route.outline_titles[k] for k in route.order or () if k in route.outline_titles]
    canon = canon_of(prompt, wa=wa_url(sheet), year=route.year, domain=domain['slug'] if domain else None)
    state = core.full_page = State(prompt, route, sheet, domain, names, canon)
    for holder in ([core] if engine is core else [core, engine]):
        holder.architect = FullPageArchitect(core)
        holder.generator = FullPageGenerator(holder.generator, core)
    state.record['visual_enforced'] = sorted(VISUAL_ENFORCED) if _enforce_visual(core.executor) else []
    review = find_in_chain(core.executor, ProductReviewExecutor)
    core.site_legal_written = {}
    if review is not None:              # the legal page is the platform's: the review does not judge it as the model's
        review.engine_written = lambda: dict(core.site_legal_written)
    core.executor = FullPageGate(core.executor, canon, state.record)
    _LOG.info('SITE_FULL_PAGE installed domain=%s', canon['domain'])
    return state


# ---- a change to a full page -----------------------------------------------------------------------------------------
def is_full_page(repository: dict) -> bool:
    try:
        return json.loads(repository.get('.omni/project.json') or '{}').get('site_route') == MANIFEST_ROUTE
    except (ValueError, AttributeError):
        return False


_CHANGED = re.compile(r'שנ[הוי]|עדכ|החל[פיף]|תחלי[פף]|במקום')
_PREFIXED = re.compile(r'(?<=[א-ת])[-־](?=[A-Za-z0-9._%+-]+@)')   # "ל-new@...": the Hebrew prefix is no part of the address
_REMOVED = re.compile(r'הסר|הסיר|תסיר|מחק|תמחק|הורד|תוריד|בטל')
_KINDS = (('money', _MONEY, ('מחיר',)), ('email', _EMAIL, ('מייל', 'דוא')),
          ('hours', re.compile(r'\d{1,2}:\d{2}'), ('שעות',)), ('phone', _PHONE, ('טלפון', 'וואטסאפ', 'נייד', 'מספר')),
          ('address', re.compile(r'(?!)'), ('כתובת',)))


def _kind(span: str) -> str:
    return next((name for name, pattern, _ in _KINDS if pattern.search(span)), 'address')


def _changed_facts(spans: list[str], followup: str, extra: tuple, page_text: str) -> list[str]:
    """The facts the page must show after an approved change. An old fact leaves only when the page no longer shows it AND
    the change is about its kind: it says to replace (and gives a new value of that kind) or to remove it. A new fact of
    the change joins when the page shows it."""
    given = {_kind(v) for v in extra}
    replaced = bool(_CHANGED.search(followup))
    removed = bool(_REMOVED.search(followup))

    def about(kind: str) -> bool:
        words = next(w for name, _, w in _KINDS if name == kind)
        return (replaced and (kind in given or (kind == 'address' and any(w in followup for w in words)))) \
            or (removed and any(w in followup for w in words))
    out = [s for s in spans if ' '.join(s.split()) in page_text or not about(_kind(s))]
    out += [v for v in dict.fromkeys(extra) if v not in out and ' '.join(v.split()) in page_text]
    return out


def _new_wa(sheet_wa: str | None, followup: str, old: str | None) -> str | None:
    """The WhatsApp of the page after the change: a number the change gives AS the WhatsApp replaces the stored one."""
    if 'וואטסאפ' not in followup or not (_CHANGED.search(followup) or 'הוסיפ' in followup or 'תוסיפ' in followup):
        return old
    from .. import section_library as L
    numbers = [m.group(0) for m in _PHONE.finditer(followup) if _digits_phone(m.group(0))]
    return L.wa(numbers[-1]) if numbers else old


def guard_modification(executor, *, repository: dict, followup: str, account_id):
    """The same executor for every build but a full page of the owner's. There it is a FullPageGate that judges the changed
    page against the request and every approved change, and whose `platform_files(candidate, spec)` the modification
    engine applies to each candidate: the platform's files follow the approved change and nothing else."""
    from .. import pricing
    from . import facts as Fx
    from . import render as R
    if not is_full_page(repository) or not pricing.owner_account(account_id):
        return executor
    try:
        stored = json.loads(repository[CANON_JSON])
        facts = json.loads(repository[R.FACTS_JSON])
        manifest = json.loads(repository['.omni/project.json'])
    except (KeyError, ValueError) as exc:
        raise R.SiteRenderDefect(f'{CANON_JSON}, {R.FACTS_JSON} or the manifest is missing or unreadable: the page cannot '
                                 'be judged') from exc
    followup = _PREFIXED.sub(' ', followup or '')
    canon = canon_of(stored['prompt'], wa=_new_wa(None, followup, stored.get('wa')), year=stored.get('year'),
                     domain=stored.get('domain'), changes=[*(stored.get('changes') or ()), followup])
    canon['legal_inputs'] = stored.get('legal_inputs')
    extra = tuple(Fx.fact_sheet(followup).spans()) + tuple(m.group(0).strip() for m in _MONEY.finditer(followup))

    def written(candidate: dict, spec) -> dict:
        """The platform's files of this candidate."""
        from ..domain_registry import domain_by_slug
        files = {p: repository[p] for p in ('app.py', 'tests/test_site.py', R.SITE_JSON, LEGAL.LEGAL_PAGE, LEGAL.LEGAL_JSON)
                 if p in repository}
        ids = [a.id for a in spec.acceptance] if spec is not None else facts['acceptance_ids']
        plan = json.loads(json.dumps(manifest))
        for entry in [*plan.get('verify', ()), *plan['web_saas_acceptance']['personas'][0]['steps']]:
            entry['acceptance_ids'] = ids
        files['.omni/project.json'] = json.dumps(plan, ensure_ascii=False, indent=1) + '\n'
        page = candidate.get(R.PAGE) if isinstance(candidate.get(R.PAGE), str) else ''
        shown = ' '.join(' '.join(parse(page).visible).split())
        spans = _changed_facts(facts['spans'], followup, extra, shown)
        files[R.FACTS_JSON] = json.dumps({**facts, 'spans': spans, 'acceptance_ids': ids}, ensure_ascii=False, indent=1,
                                         sort_keys=True) + '\n'
        files[CANON_JSON] = json.dumps(canon, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        domain = domain_by_slug(canon['domain']) if canon.get('domain') else None
        if domain is not None and page:
            try:
                kept = json.loads(repository.get(LEGAL.LEGAL_JSON) or 'null')
                if not kept or kept.get('collects') != LEGAL.collects(page):     # what the page collects changed
                    was = canon['legal_inputs']
                    content = {'name': was['name'], 'title': was['name'], 'description': was['name'],
                               'direction': was['direction'], 'year': canon['year']}
                    files.update(LEGAL.files(domain, content, page, was['contract'], script=was['script']))
            except (KeyError, ValueError, TypeError, AttributeError) as exc:     # the gate reports the stale legal page
                _LOG.warning('SITE_FULL_PAGE_LEGAL_REFUSED %s: %s', type(exc).__name__, str(exc)[:200])
        return files

    def platform_files(candidate: dict, spec) -> dict:
        out = {p: t for p, t in candidate.items() if p in repository or not _models_own(p)}
        out.update(written(candidate, spec))
        page = out.get(R.PAGE)
        if isinstance(page, str):
            page = _root_tag(page)
            if canon.get('domain'):
                page = _link_legal(page)
            out[R.PAGE] = _with_csp(page)
        return out

    def frozen(candidate: dict, spec) -> dict:
        files = written(candidate, spec)
        return {p: (files[p], repository.get(p)) for p in files}

    if repository.get('app.py') != R.APP_PY:
        _LOG.warning('SITE_FULL_PAGE_SERVER_DIFFERS the stored server is an earlier version of the platform\'s')
    _enforce_visual(executor)
    return FullPageGate(executor, canon, {'schema': MANIFEST_ROUTE, 'rounds': 0}, frozen, platform_files)


def platform_files_of(executor):
    """What the modification engine applies to each candidate; None for every build but a guarded full page."""
    return executor.platform_files if isinstance(executor, FullPageGate) else None


# ---- money -----------------------------------------------------------------------------------------------------------
def no_budget_for_return(gateway, returns: list) -> str:
    """Why the build's budget no longer holds another return to the developer; '' = it does. The need is an estimate: what
    the last return cost, else what writing and reviewing this page has cost so far. The budget is the routed gateway's own
    (whatever cap was bound on it); no cap is set here."""
    policy_of = getattr(gateway, '_call_policy', None)
    policy = policy_of() if callable(policy_of) else getattr(gateway, 'policy', None)
    state = getattr(gateway, 'state', None)
    records = getattr(getattr(gateway, 'recorder', None), 'records', None)
    if policy is None or state is None or not isinstance(records, list):
        return ''
    last = (returns[-1].get('spent') or {}).get('metered_usd') if returns else None
    need = Decimal(last) if last is not None else sum(
        (Decimal(str(r.metered_cost_usd)) for r in records
         if getattr(r, 'kind', None) == 'provider_call' and r.metered_cost_usd is not None
         and r.task_type in ('codegen', 'repair', 'review')), Decimal('0'))
    remaining = Decimal(str(policy.external_budget_usd)) - Decimal(str(state.external_spend_usd))
    if remaining >= need:
        return ''
    return (f'the build budget has ${remaining:.4f} left and a return is estimated at ${need:.4f}: the version that '
            f'passed ships, with the findings open')
