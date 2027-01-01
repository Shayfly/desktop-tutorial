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
    browser refuses what a static rule cannot see;
  * the site engine's page (docs/design/site-engine.md, package P3): the writer gets the director's brief as intent; the
    platform writes the site record (key `site` of the manifest); a page reaches a function only through BINDINGS; and
    the controls are tried in a real browser (PROBE_SCRIPT). Only security, invented facts, broken controls, the phone
    layout, the record's names and pictures drawn by code block; everything about taste is advice (advice()).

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

from ..browser_probe import BROWSER_PROFILE
from ..verification_verdict import NOT_VERIFIED_ID
from ..sandbox_script import staged_script
from . import legal as LEGAL
from . import same_value
from .change_allows import NO_WHATSAPP, Scope
from . import numbers as N

_LOG = logging.getLogger(__name__)
REASON = 'owner_full_page'
MANIFEST_ROUTE = 'full_page/1'
CANON_JSON = 'content/full_page.json'
# publishing asks for the content-site marker (site_publish.snapshot.MARKER); this route has no content document
MARKER_TEXT = json.dumps({'site_route': MANIFEST_ROUTE}) + '\n'
REQUIREMENT = 'FULL-PAGE-RULES'
GATE_ID = 'gate-FULL_PAGE'
NOT_READ = 'the facts the page states could not be checked against the customer\'s words'
# blocking on this route whatever OMNI_VISUAL_QA_ENFORCE says (visual_qa.RULES); every other build is as it was
VISUAL_ENFORCED = frozenset({'no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'float_overlap', 'header_covered',
                             'unlabelled_field', 'unnamed_control', 'rtl_mismatch'})
MIN_HEBREW_LETTERS = 100
GOOGLE_FONT_HOSTS = ('fonts.googleapis.com', 'fonts.gstatic.com')
MAX_FINDINGS = 20

PROBE_VIEWPORTS = {'mobile': (390, 844, True), 'desktop': (1280, 800, False)}
PROBE_MARK = 'OMNI_FULL_PAGE_PROBE '
_HEBREW = re.compile(r'[א-ת]')
_EMAIL = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
_IMAGE_NAME = re.compile(r'\.(?:png|jpe?g|webp|gif|svg)$', re.I)
# the page's scripts neither load, send, open nor navigate anything. The CSP (csp_of) is what stops the browser; these
# name the same thing to the developer, and catch navigation, which a CSP does not stop
_OUTSIDE = r'''\s*["'`]\s*(?:https?:|//|data:)'''            # a literal that names something outside the product
_SCRIPT_RULES = tuple(re.compile(p) for p in (
    r'\bfetch\s*\(|\bXMLHttpRequest\b|\bsendBeacon\b|\bWebSocket\b|\bEventSource\b|\beval\s*\(|\bnew\s+Function\b|'
    r'\bFunction\s*\(\s*["\'`]',
    r'(?<![\w.$-])import\b',                                             # static and dynamic imports
    r'\.\s*(?:action|formAction|href)\s*=(?!=)',
    r'setAttribute(?:NS)?\s*\([^)]*?["\'`](?:action|formaction|href)["\'`]',
    r'\[\s*["\'`](?:action|formAction|href)["\'`]\s*\]',
    # a picture's source may follow the reader (a lightbox): the CSP keeps pictures to this site. A literal outside is refused
    r'(?:\.\s*(?:src|srcset)|\[\s*["\'`](?:src|srcset)["\'`]\s*\])\s*=' + _OUTSIDE,
    r'setAttribute(?:NS)?\s*\(\s*["\'`](?:src|srcset)["\'`]\s*,' + _OUTSIDE,
    r'\bwindow\s*\.\s*open\b',
    r'\b(?:window|self|globalThis|top|parent|document|navigator)\s*\[',
    r'\blocation\s*(?:=(?!=)|\.\s*(?:href\s*=(?!=)|assign\b|replace\b))',
    r'\bnew\s+Image\b|createElement\s*\(\s*["\'`](?:script|iframe|frame|img|form|link|object|embed|meta|base)\b',
    r'\bdocument\s*\.\s*write',
))
# a script's own `open` (a drawer's open()) is not window.open: its definition, and a call of it that names no address
_OPEN = re.compile(r'(?<![\w.$])open\s*\(\s*')
_OWN_OPEN = re.compile(r'\bfunction\s+open\s*\(|\b(?:const|let|var)\s+open\s*=')
# a string a script hands to CSS or to an observer ('0px 0px -8% 0px'): a measure, not a text anybody reads
_MEASURE = r'-?\d+(?:\.\d+)?(?:px|%|rem|em|vh|vw|svh|deg|ms|s)?'
_CSS_VALUE = re.compile(rf'\s*(?:{_MEASURE}(?:[\s,/]+{_MEASURE})+|(?:translate[XY3d]*|scale[XY]?|rotate|calc|rgba?|hsla?)'
                        r'\([\d\s.,%/+*a-z-]*\))\s*')
_UNSAID_DATA = re.compile(r'data-(?:delay|duration|speed|offset|stagger|parallax|depth|threshold|order|index|step-index|slide)')
# a position a script moves a slide to ("-100%", "50% 50%"): 0, 50 and whole hundreds only, so "30%" stays a claim
_POSITION = re.compile(r'\s*-?(?:0|50|\d00)%(?:\s+-?(?:0|50|\d00)%)?\s*')
_NUMBER = re.compile(r'-?\d+(?:\.\d+)?(?:ms|s|px)?')
_UNSAID_META = frozenset({'og:image:width', 'og:image:height'})
_BARE_STEP = re.compile(r'\s*[1-9]\s*')
_DELEGATED = re.compile(r"(?m)^Chosen by 148AI on the user's behalf \(recommended defaults\): (.*)$")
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


def _silent(name: str, value: str) -> bool:
    """An attribute that says nothing to a visitor: the platform's own names, a size, an animation's timing."""
    if name.startswith('data-148-') or name in ('width', 'height', 'viewbox', 'sizes'):
        return True
    return _UNSAID_DATA.fullmatch(name) is not None and _NUMBER.fullmatch(value.strip()) is not None


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.visible: list[str] = []            # the body's text, one entry per block
        self.places: list[tuple[int, bool]] = []    # per entry of visible: its <section>, and whether it is a list item
        self.items: dict[int, list[int]] = {}   # per section: the sizes of its lists, then its <h3> count
        self.headed: dict[int, int] = {}
        self._sections, self._section = [0], 0
        self.section_ids: dict[int, str | None] = {}      # per <section> index: its id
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
            self.section_ids[self._section] = a.get('id')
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
            elif (a.get('name', '').lower() not in ('viewport', 'theme-color', 'color-scheme') and a.get('content')
                  and a.get('property', '').lower() not in _UNSAID_META):
                self.said.append(a['content'])
        else:
            self.said.extend(v for k, v in a.items() if v and k not in _NOT_SAID and not k.startswith('on')
                             and not _silent(k, v) and (_SAYS.search(v) or k.startswith('data-') or k in ('alt', 'title', 'aria-label',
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


# ---- the platform's form script --------------------------------------------------------------------------------------
# wa.me pre-fills only `text`, so a GET of the fields loses what the visitor typed. This one script writes the message.
# The number is baked in (never read from the page), and it is the only script the writer's script rules do not judge:
# byte for byte, for this site's number. It listens on the window as the event bubbles, after the page's own listeners:
# a send they refused (preventDefault) stays refused. Open: a page script that stops the event, or calls form.submit(),
# gets the browser's own GET, to the form's action, which the policy holds to wa.me and not to a number.
_FORM_CODE = ('window.addEventListener("submit",function(e){var f=e.target,b=e.submitter;'
              'if(e.defaultPrevented||!e.isTrusted||!f.matches("form"))return;'
              'e.preventDefault();var L=' + json.dumps(LEGAL.FORM_FIELDS, ensure_ascii=False, separators=(',', ':')) + ',t=[];'
              'new FormData(f).forEach(function(v,k){v=String(v).trim();if(v)t.push((L[k]||k)+": "+v);});'
              'var u=__WA__+"?text="+encodeURIComponent(t.join("\\n"));'
              'if(String(b&&b.getAttribute("formtarget")||f.getAttribute("target")).toLowerCase()==="_blank")'
              'window.open(u,"_blank","noopener");else location.href=u;});')
_FORM_TAG = re.compile('<script>' + re.escape(_FORM_CODE).replace('__WA__', r'"https://wa\.me/\d+"') + '</script>')


def form_code(wa: str) -> str:
    return _FORM_CODE.replace('__WA__', json.dumps(wa))


class _Closes(HTMLParser):
    """Where the last </body> and </html> stand as tags: one written inside a comment or a script is no tag."""

    def __init__(self):
        super().__init__()
        self.at: dict = {}

    def handle_endtag(self, tag):
        if tag in ('body', 'html'):
            self.at[tag] = self.getpos()


def _at_the_end(html: str, markup: str) -> str:
    closes = _Closes()
    closes.feed(html)
    closes.close()
    spot = closes.at.get('body') or closes.at.get('html')
    if spot is None:
        return html + markup
    at = sum(len(line) + 1 for line in html.split('\n')[:spot[0] - 1]) + spot[1]
    return html[:at] + markup + html[at:]


def _with_form_script(html: str, canon: dict) -> str:
    """The page with the platform's form script, once, when it has a form; an earlier one (another number) is replaced."""
    html = _FORM_TAG.sub('', html)
    if not canon['wa'] or not parse(html).forms:
        return html
    return _at_the_end(html, f'<script>{form_code(canon["wa"])}</script>')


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
    out = same_value.mask(' '.join(text.split()), sheet.customer, tuple(p.get('span') or '' for p in sheet.prices))
    for value in sorted({' '.join(v.split()) for v in values if v}, key=len, reverse=True):
        out = re.sub(rf'(?<![\d,.]){re.escape(value)}(?![\d]|[,.]\d)', ' ', out)
    ours = {e['e164'] for e in sheet.phones}
    out = _PHONE.sub(lambda m: ' ' if _digits_phone(m.group(0)) in ours else m.group(0), out)
    year = re.escape(canon['year'])
    return re.sub(rf'©\s*{year}|{year}\s*©', ' ', out)


# Figures of speech the copy patterns read as facts (the owner, 2027-01-01). Closed on purpose, each only as its own clause:
# advice to the visitor with a fixed ending ("הכי טוב לבוא רעבים"), a "two X, one Y" of things that are not countable facts,
# a gift to the senses, a mature taste. Any other wording, a count of branches, dishes or years, and a free dish stay judged.
_OPENS = r'(?:^|(?<=[.!?,;:–—]))\s*'
_ENDS = r'(?=\s*(?:[.!?,;:–—]|$))'
_IDIOMS = re.compile('|'.join((
    _OPENS + r'ו?הכי טוב (?:לבוא|להגיע|להזמין|לאכול|לטעום) (?:רעבים|מראש|חם|לאט|ביחד|יחד|בידיים)' + _ENDS,
    _OPENS + r'(?:שני|שתי) (?:טעמים|עולמות|לבבות), (?:סיפור|שולחן|לב|ביס) אחד' + _ENDS,
    r'(?:' + _OPENS + r'|(?<![א-ת])(?:זו|זאת|זה|היא) )מתנה (?:לחיך|לחושים|ללב|לנשמה|לעיניים)' + _ENDS,
    r'(?<![א-ת])(?:בוגר טעם|טעם בוגר)(?=\s*(?:[.!?,;:–—]|$)|\s+ו[א-ת])')))


def _claims(texts, canon: dict, implied: frozenset = frozenset()) -> list[str]:
    """Each text against the library's own copy validator (validate._text_problems), claims blocking."""
    from . import validate as V
    sheet, _ = sheet_of(canon)
    out: list[str] = []
    for text in texts:
        if _ENUMERATOR.match(text):
            continue
        plain = _IDIOMS.sub(' ', ' '.join(_masked(text, canon).split()))
        for problem in V._text_problems('page', plain, sheet, 'block', implied=implied):
            if problem.code != 'NOT_HEBREW':
                out.append(f'the page says {" ".join(text.split())[:80]!r}: {problem.why} ({problem.code})')
    return out


_STEP = re.compile(r'(שלב\s*)(\d{1,2})(?![\d,.%])')


_STEP_WORD = re.compile(r'ה?(?:שלבים|שלב|צעדים|צעד|דרכים|אפשרויות)')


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
        bare = sorted(int(text) for text, _ in blocks if _BARE_STEP.fullmatch(text))
        numbered = len(bare) > 1 and bare == list(range(1, len(bare) + 1))      # 1, 2, 3 each in its own circle
        counts = frozenset(str(n) for n in [*page.items.get(section, ()), page.headed.get(section, 0), steps] if n > 1)
        for text, item in blocks:
            if numbered and _BARE_STEP.fullmatch(text):
                continue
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


OTHER_LANGUAGE_WORDS = 5        # a shorter run of Latin or Arabic words is a brand, a dish's or a foreign term's name
_FOREIGN_WORD = re.compile(r'[A-Za-z]{2,}|[\u0621-\u064a]{2,}')
_FIGURE = re.compile(r'<figure\b[^>]*>(.*?)</figure>', re.I | re.S)
_SIGNATURE = re.compile(r'<(figcaption|cite)\b[^>]*>.*?</\1>', re.I | re.S)
_PICTURED = re.compile(r'<(?:img|picture|svg|video|iframe|canvas)\b', re.I)
_ANY_TAG = re.compile(r'<[^>]*>')


def _other_language(blocks, said: str) -> list[str]:
    """A block of the Hebrew page written wholly in another language, unless the customer wrote it."""
    theirs = said.casefold()
    return [f'a block of text in another language than the page: {" ".join(t.split())[:80]!r}; write it in Hebrew' for t in blocks
            if not _HEBREW.search(t) and len(_FOREIGN_WORD.findall(t)) >= OTHER_LANGUAGE_WORDS
            and ' '.join(t.split()).casefold() not in theirs]


def _signed_praise(html: str, said: str) -> list[str]:
    """Words signed with a name (a figure with a caption or a citation and no picture) that the customer did not write:
    praise nobody gave, also without quotation marks."""
    out = []
    for inside in _FIGURE.findall(html):
        if not _SIGNATURE.search(inside) or _PICTURED.search(inside):
            continue
        words = ' '.join(_ANY_TAG.sub(' ', _SIGNATURE.sub(' ', inside)).split())
        if len(words.split()) >= 4 and words not in said:
            out.append(f'signed words the customer did not write: {words[:80]!r}; show praise only as he wrote it')
    return out


def page_findings(html: str, canon: dict, scripts: dict | None = None) -> list[str]:
    """What is wrong with the page, as sentences; [] is a pass. `scripts`: {path: text} of the page's own script files."""
    from .legal import FORM_FIELDS
    page = parse(html)
    ours = form_code(canon['wa']) if canon['wa'] else None
    page.scripts = [code for code in page.scripts if code != ours]      # the model's: the platform's own is not judged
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
        texts += [t for found in _JS_TEXT.findall(code) for t in found
                  if _SAYS.search(t) and '<' not in t and not _CSS_VALUE.fullmatch(t) and not _POSITION.fullmatch(t)]
    out += _claims(dict.fromkeys(texts), canon)
    out += _other_language(page.visible, said_by_customer) + _signed_praise(html, said_by_customer)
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
                        and _host(url) != 'wa.me' and not _said_address(url.strip(), said_by_customer)):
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
        if _calls_window_open(code):
            out.append("a script uses 'open(': the page loads, sends, opens and evaluates nothing")
    out += _control_findings(page) + _binding_findings(page, canon)
    for tag, a in page.tags:
        if tag == 'img' and a.get('src', '').strip().lower().startswith('data:'):
            out.append('a picture drawn by code: an <img> whose src is data:, not a picture file of the site')
    return list(dict.fromkeys(out))


_SAID_URL = re.compile(r'(?:https?:)?//[^\s"\'<>()]+|www\.[^\s"\'<>()]+', re.I)


def _address(url: str) -> tuple:
    """(host without www, path without a closing slash or a sentence's punctuation, query) of an address."""
    url = url.rstrip('.,;:!?')
    parsed = urlparse(url if '//' in url else '//' + url)
    return (parsed.hostname or '').removeprefix('www.'), parsed.path.rstrip('/'), parsed.query


def _said_address(url: str, said: str) -> bool:
    """The customer wrote this address: compared as host and path, never as a piece of a longer one."""
    if not url.lower().startswith(('http:', 'https:', '//')):
        return url in said.split()
    return _address(url) in {_address(found) for found in _SAID_URL.findall(said)}


def _calls_window_open(code: str) -> bool:
    own = _OWN_OPEN.search(code) is not None
    for found in _OPEN.finditer(code):
        before, after = code[:found.start()].rstrip(), code[found.end():]
        if before.endswith('function') or re.match(r'[^()]*\)\s*\{', after):       # a definition, not a call
            continue
        if not own or after[:1] in ('"', "'", '`') or after.startswith(('location', 'http')):
            return True
    return False


# ---- the controls ----------------------------------------------------------------------------------------------------
def _control_findings(page: _Page) -> list[str]:
    """A link or a toggle that leads nowhere. What a button does when pressed is tried in the browser (PROBE_SCRIPT)."""
    out: list[str] = []
    ids = [a['id'] for _, a in page.tags if a.get('id')]
    for twice in sorted({i for i in ids if ids.count(i) > 1}):
        out.append(f'the id {twice!r} is on {ids.count(twice)} elements: a link or a control cannot tell them apart')
    known = set(ids)
    for tag, a in page.tags:
        href = a.get('href', '').strip()
        if tag == 'a' and 'href' in a and href in ('', '#'):
            out.append('a dead link: <a href="#"> leads nowhere')
        elif tag == 'a' and href.startswith('#') and href[1:] not in known and href != '#top':
            out.append(f'a broken link: {href} names no element of the page')
        for target in a.get('aria-controls', '').split():
            if target not in known:
                out.append(f'a control of {target!r}, which is no element of the page')
    return out


# ---- the functions a page may reach ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class Binding:
    """One way the page reaches a function: what the writer is told, what an element that claims it must be (data-148-fn),
    and which elements the platform marks with it."""
    rule: object                                 # canon -> the writer's sentence
    fits: object                                 # (tag, attributes, canon) -> bool


BINDINGS = {
    'contact_whatsapp': Binding(
        lambda canon: (f'WhatsApp: a link to {canon["wa"]}, or a form <form method="get" action="{canon["wa"]}" '
                       f'data-wa="{canon["wa"]}"> with fields named only from: {", ".join(LEGAL.FORM_FIELDS)} '
                       f'({" / ".join(LEGAL.FORM_FIELDS.values())}).'),
        lambda tag, a, canon: bool(canon['wa']) and (
            (tag == 'form' and a.get('action') == canon['wa']) or
            (tag == 'a' and urlparse(a.get('href', '')).hostname == 'wa.me'
             and urlparse(a.get('href', '')).path == urlparse(canon['wa']).path))),
    'call': Binding(
        lambda canon: 'Call: every phone number shown is a link <a href="tel:+972..."> in the international form.',
        lambda tag, a, canon: tag == 'a' and a.get('href', '').startswith('tel:')),
    'legal_page': Binding(
        lambda canon: f'The footer links to <a href="{LEGAL.HREF}">מידע משפטי ופרטיות</a>.',
        lambda tag, a, canon: tag == 'a' and a.get('href') == LEGAL.HREF),
}


def functions_of(canon: dict) -> list[dict]:
    """The functions of this site, from the customer's facts and the platform's own: never from the designer."""
    sheet, _ = sheet_of(canon)
    on = {'contact_whatsapp': bool(canon['wa']), 'call': bool(sheet.phones), 'legal_page': bool(canon.get('domain'))}
    return [{'id': k, 'kind': k, 'binding': k, 'state': 'on'} for k in BINDINGS if on[k]]


def _binding_findings(page: _Page, canon: dict) -> list[str]:
    out = []
    for tag, a in page.tags:
        name = a.get('data-148-fn')
        if name is None:
            continue
        if name not in BINDINGS:
            out.append(f'data-148-fn="{name}" is no function of this site: only {sorted(BINDINGS)} exist')
        elif not BINDINGS[name].fits(tag, a, canon):
            out.append(f'a <{tag}> says it is the function {name!r} and is not its element')
    return out


_TAG_OF_A_FUNCTION = re.compile(r'<(a|form)\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.I)
_CODE_BLOCKS = re.compile(r'(<(script|style)\b.*?</\2\s*>|<!--.*?-->)', re.I | re.S)


def _with_hooks(html: str, canon: dict) -> str:
    """The page with data-148-fn on every element that is one of BINDINGS and does not say so yet."""
    html = _with_form_script(html, canon)          # and the platform's script that sends the form's words
    def mark(found):
        tag = found.group(0)
        parsed = parse(tag).tags
        if not parsed or 'data-148-fn' in parsed[0][1]:
            return tag
        name, attrs = parsed[0]
        hook = next((k for k, b in BINDINGS.items() if b.fits(name, attrs, canon)), None)
        return tag if hook is None else f'{tag[:len(name) + 1]} data-148-fn="{hook}"{tag[len(name) + 1:]}'
    pieces = _CODE_BLOCKS.split(html)          # [text, block, its tag name, text, ...]: a script's strings are not tags
    return ''.join(_TAG_OF_A_FUNCTION.sub(mark, piece) if i % 3 == 0 else piece if i % 3 == 1 else ''
                   for i, piece in enumerate(pieces))


# ---- the record's names ----------------------------------------------------------------------------------------------
def brief_sections(brief) -> list[dict]:
    """The sections of the brief's pages (`148ai.design_brief/2`); [] for /1, which names none."""
    if not isinstance(brief, dict):
        return []
    return [s for page in brief.get('pages') or () if isinstance(page, dict)
            for s in page.get('sections') or () if isinstance(s, dict) and s.get('id')]


def _same_file(src: str, path: str) -> bool:
    from ..repository_assets import names_file
    return names_file(src, path)


_OWN_FILE = re.compile(r'(?:^|/)assets/148ai-own-[0-9]+\.\w+$')


def own_standing(html: str, files) -> dict:
    """{asset id: the srcs} of the customer's own pictures that stand in a picture's place: an img the platform marked as
    his (data-148-own) whose file is one of the repository's own-picture files. A mark with no such file is nothing."""
    held = [p for p in files if _OWN_FILE.search(p)]
    out: dict = {}
    for tag, a in parse(html).tags:
        if tag == 'img' and 'data-148-own' in a and a.get('data-148-asset') \
                and any(_same_file(a.get('src', ''), p) for p in held):
            out.setdefault(a['data-148-asset'], set()).add(a['src'])
    return out


def name_findings(html: str, sections: list[str], assets: list[dict], files=()) -> list[str]:
    """A section of the brief that is missing or repeated; a picture of the site that is not shown under its id, or an id
    that shows two different files. `assets`: [{id, file}], the pictures that exist on this build."""
    page = parse(html)
    own = own_standing(html, files)
    out = []
    ids = [a.get('id') for _, a in page.tags]
    for sid in sections:
        if ids.count(sid) != 1:
            out.append(f'the section {sid!r} of the design brief is on the page {ids.count(sid)} times: an element with '
                       f'id="{sid}", once')
    shown: dict = {}
    for tag, a in page.tags:
        if a.get('data-148-asset'):
            shown.setdefault(a['data-148-asset'], []).append((tag, a.get('src', '')))
    for asset, places in sorted(shown.items()):
        if len({src for _, src in places if src not in own.get(asset, ())}) > 1:
            out.append(f'data-148-asset="{asset}" is on two different pictures: one id, one file')
    for asset in assets:
        if not asset.get('file') or asset['id'] in own:      # his own picture stands there
            continue
        # the writer is told ONE address: the platform's marker when the picture has one (it becomes the file before the checks)
        if not any(tag == 'img' and (_same_file(src, asset['file']) or src == asset.get('marker'))
                   for tag, src in shown.get(asset['id'], ())):
            out.append(f'the picture {asset["id"]!r} is not on the page: <img data-148-asset="{asset["id"]}" '
                       f'src="{asset.get("marker") or asset["file"]}">')
    return out


# ---- advice: taste, never a refusal ----------------------------------------------------------------------------------
_ROOT_BLOCK = re.compile(r':root\s*\{[^}]*\}')
_HEX_COLOUR = re.compile(r'#[0-9a-fA-F]{3,8}\b')
_MOVES_LAYOUT = re.compile(r'transition\s*:[^;}]*\b(?:width|height|top|left|right|bottom|margin|padding)\b')


def root_tokens(html: str) -> dict:
    """The custom properties the page declares in :root."""
    out: dict = {}
    for css in parse(html).styles:
        for block in _ROOT_BLOCK.findall(css):
            for name, value in re.findall(r'(--[\w-]+)\s*:\s*([^;}]+)', block):
                out.setdefault(name, value.strip())
    return out


def advice(html: str, brief=None) -> list[str]:
    """What a designer might still improve. It is written to the evidence and never fails a build."""
    page = parse(html)
    css = '\n'.join(page.styles)
    out = []
    loose = len(_HEX_COLOUR.findall(_ROOT_BLOCK.sub(' ', css)))
    if loose:
        out.append(f'{loose} colours are written outside :root: a change of colour will miss them')
    if _MOVES_LAYOUT.search(css):
        out.append('a transition moves the layout (width, height, position or margin); transform and opacity are smoother')
    if ('@keyframes' in css or 'transition' in css) and 'prefers-reduced-motion' not in css:
        out.append('the page moves and says nothing for prefers-reduced-motion')
    if any(t == 'li' for t, _ in page.tags) and not any('data-148-item' in a for _, a in page.tags):
        out.append('no repeated item is marked data-148-item: a later catalogue cannot lift them')
    parts = {a.get('data-148-part') for _, a in page.tags}
    for component in (brief or {}).get('components') or ():
        if isinstance(component, dict) and component.get('id') not in parts:
            out.append(f'the component {component.get("id")!r} of the brief has no data-148-part')
    links = {a.get('href') for t, a in page.tags if t == 'a'}
    for item in ((brief or {}).get('navigation') or {}).get('items') or ():
        to = str(item.get('to') or '').rsplit('/', 1)[-1]
        if f'{to}.html' in links:            # a site of several pages: the item leads to a page of its own
            continue
        if to and f'#{to}' not in links:
            out.append(f'the menu item {item.get("label")!r} of the brief has no link to #{to}')
    return out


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


def check(repository: dict, canon: dict, platform_pictures: dict | None = None) -> list[str]:
    """`platform_pictures`: {path: text} of the .svg files the platform itself carries (the logo kit): any other .svg of
    the site is a picture drawn by code."""
    from .render import PAGE
    if canon.get('pages'):          # a site of several pages (OMNI_SITE_FREE_PAGES)
        from . import free_pages
        return free_pages.check(repository, canon, platform_pictures)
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
    if canon['wa'] and page.forms and form_code(canon['wa']) not in page.inline_scripts:
        out.append('the page has a form and not the platform\'s script that sends what the visitor typed: end the page with '
                   '</body></html> and leave no comment open')
    for path, text in sorted(repository.items()):
        if path.lower().endswith('.svg') and path.startswith(('assets/', 'public/')) and isinstance(text, str) \
                and path != 'public/148ai-badge.svg':
            out += _svg_findings(path, text, canon)
            if (platform_pictures or {}).get(path) != text:
                out.append(f'{path}: a picture drawn by code (an SVG file the page writer made): use the pictures of the '
                           'site, or no picture')
    for function in functions_of(canon):
        name = function['id']
        if name != 'legal_page' and not any(BINDINGS[name].fits(t, a, canon) for t, a in page.tags):
            out.append(f'the page gives no way to the function {name!r}: {BINDINGS[name].rule(canon)}')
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
    brief: dict | None = None                    # the director's brief of this build (core.site_brief)
    assets: list = field(default_factory=list)   # the pictures that exist on this build (core.site_assets)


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


def asset_records(repository: dict, html: str, brief, assets: list) -> list[dict]:
    """The record's pictures: every id the page shows and every picture of the build, with the file the site carries."""
    from ..repository_assets import file_bytes
    planned = {a.get('id'): a for a in (brief or {}).get('assets') or () if isinstance(a, dict)}
    given = {a['id']: a for a in assets}
    shown: dict = {}
    for tag, a in parse(html).tags:
        if a.get('data-148-asset') and tag == 'img' and a.get('src'):
            shown.setdefault(a['data-148-asset'], (a['src'], a.get('alt', '')))
    out = []
    for name in dict.fromkeys([*given, *shown]):
        row, (src, alt) = {**planned.get(name, {}), **given.get(name, {})}, shown.get(name, ('', ''))
        path = row.get('file') or next((p for p in repository if src and _same_file(src, p)), None)
        if path not in repository:
            continue
        out.append({'id': name, 'role': row.get('role'), 'file': path,
                    'sha256': hashlib.sha256(file_bytes(path, repository[path])).hexdigest(),
                    'alt': row.get('alt') or alt, 'subject': row.get('subject'), 'source': row.get('source'),
                    'width': row.get('width'), 'height': row.get('height')})
    return out


def site_record(repository: dict, html: str, *, canon: dict, contract: dict, brief, assets: list) -> dict:
    """The site record, key `site` of the manifest: what a change, a later page and an export read about this site."""
    from .render import PAGE
    named = [s['id'] for s in brief_sections(brief)]
    sections = named or [a['id'] for t, a in parse(html).tags if t == 'section' and a.get('id')]
    return {'schema': '148ai.site/1',
            'pages': [{'id': 'home', 'path': '/', 'file': PAGE, 'sections': sections}],
            'functions': functions_of(canon),
            'design': {'brief': brief, 'fingerprint': contract.get('fingerprint'), 'tokens': root_tokens(html)},
            'assets': asset_records(repository, html, brief, assets)}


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
        out[R.PAGE] = _with_csp(_with_hooks(html, state.canon))
    ids = [a.id for a in state.spec.acceptance]
    manifest = json.loads(R.project_json(sheet, ids, contract))
    manifest['site_route'] = MANIFEST_ROUTE
    if isinstance(out.get(R.PAGE), str):
        manifest['site'] = site_record(out, out[R.PAGE], canon=state.canon, contract=contract, brief=state.brief,
                                       assets=state.assets)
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
    if state.canon.get('pages'):
        from . import free_pages
        free_pages.finish(out, state, contract)
    return out


def assets_of(core) -> list:
    """core.site_assets: the records of the pictures this build holds (site_art.EngineArt leaves them, on a new build and on a
    resumed one). An engine build with its picture maker and no records has pictures that were never placed, or never made:
    no page is written or judged without them."""
    records = getattr(core, 'site_assets', None)
    if records is None and getattr(core, 'site_engine_art', None) is not None:
        from .agents import SiteRenderDefect
        raise SiteRenderDefect('the pictures of this engine build are not on it (core.site_assets is missing): the page is '
                               'not written without them')
    return list(records or ())


class FullPageTransform:
    """Runs the transforms already installed, then writes the platform's files; keeps their attributes (redact_text)."""

    def __init__(self, inner, core):
        self._inner, self._core = inner, core

    def __call__(self, repository):
        repository = self._inner(repository) if self._inner is not None else repository
        state = self._core.full_page
        state.brief = getattr(self._core, 'site_brief', None)
        state.assets = assets_of(self._core)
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


# the sticky bar's rule, told to the page writers; visual_qa 'header_covered' is what checks it
HEADER_RULE = ('A sticky or fixed top bar stays above everything that scrolls under it: give it an opaque (or blurred and nearly '
               'opaque) background and a z-index higher than every other layer of the page (hero headline, buttons, pictures, '
               'animated elements). Only an open menu or dialog may cover it.')


# ---- the agents ------------------------------------------------------------------------------------------------------
def rules_text(state: State, brief=None, assets=()) -> str:
    """What the developer is told (the spec's FULL-PAGE-RULES requirement): the director's intent, then the few things
    that are checked. `brief`: the design brief of the build; `assets`: the pictures that exist, [{id, file, ...}]."""
    sheet, canon = state.sheet, state.canon
    brief = brief if isinstance(brief, dict) else {}
    lines = [
        'This product is ONE web page. Write ONLY public/index.html. The platform writes app.py, tests, '
        '.omni/project.json and the legal page itself and discards any you write.',
        'The page starts <html lang="he" dir="rtl">, has <meta name="viewport" content="width=device-width, initial-scale=1">, '
        'and all its CSS and JavaScript inside it. All content is in the HTML itself and reads without JavaScript. Design it '
        'for a 390px phone and for a 1280px screen; nothing scrolls sideways; a floating button never covers a control or '
        'text. No word is cut by the edge of the screen: size big headings so the longest word fits a 360px screen even before '
        'the web font has loaded (the fallback font is wider than a condensed one).',
        'You are the designer of THIS business, not the filler of a template. Composition, layout, type scale, sections and '
        'their order, navigation and ornament are yours: break the column, let pictures be large and bleed off the edge, set '
        'headlines big. A page another business could use unchanged is a failure.',
        'Identity lives in tokens: declare every colour, font, type step, spacing, radius and motion timing as a custom '
        'property in :root, the design contract colours exactly as "--color-primary: <value>". Use the variables below it.',
        'External resources: Google Fonts only. No iframe, fetch, XHR, sendBeacon, WebSocket, eval or javascript: URL.',
        'No picture drawn by code: no SVG file, no <img src="data:...">, and no inline <svg> or <canvas> shown larger than '
        'an icon (64px). The pictures of the site are the only pictures.',
        'The brand is the business name set in type. Draw no emblem, monogram or mark beside it, of any size: no <svg>, <canvas>, '
        'emoji, CSS shape or pseudo-element. Only a logo file listed among the pictures is shown as a mark.',
        HEADER_RULE,
        'Motion has a purpose (it leads the eye, shows where something came from, ties a picture to what is read). Animate '
        'transform and opacity. Honour prefers-reduced-motion. Content is visible without script: hide nothing in CSS that '
        'only a script reveals (add the class that hides from the script itself).',
        'A side menu, drawer or other panel that opens is opened by a <button type="button" aria-controls="<panel id>" '
        'aria-expanded="false">; the script sets aria-expanded. Closed, the panel is out of the way: visibility:hidden (not '
        'only moved off screen), so nothing in it takes focus. Over the page (position:fixed) it also closes with Escape and '
        'returns focus to its button, and has a close button <button type="button" data-148-close>; a dialog '
        '(aria-modal="true") takes focus when it opens and keeps Tab inside. Every button does something visible.',
        'Names, so a later change finds things: <section id="..."> per section; data-148-part="header", "nav", "footer" or a '
        'component id on shared parts; data-148-item and data-148-field on repeated items (dishes, services, products).',
        'A time range is wrapped in <bdi dir="ltr">, or right to left shows it reversed.',
        'State no number, price, percentage, year or count the customer did not write, and no e-mail they did not give. '
        'No testimonials, ratings or statistics of your own.',
        'Show each of these exactly as written: ' + ' | '.join(sheet.spans()),
        'Every control has a visible label or aria-label.',
        'A phone number is never broken over two lines (white-space:nowrap), and the business name in the header stays on one '
        'line on a phone when it fits. Words over a picture have a shade behind them strong enough to read on any part of it.',
        'Every word the page ever shows is written in the HTML: scripts show, hide and move elements and never add text of their '
        'own. Every address is written in an href or action of the HTML; no script changes one or sends the visitor anywhere.',
        'Each dish or product shows the price the customer wrote for that very item, next to its name. State nothing about the '
        'business the customer did not write: no certification, allergen, accessibility, opening day, delivery area or name of a person.',
    ]
    if state.order_names:
        lines.append('The customer gave this outline; inside <main> these headings appear exactly and in this order: '
                     + ' | '.join(state.order_names))
    functions = functions_of(canon)
    lines += [BINDINGS[f['id']].rule(canon) for f in functions]
    if not canon['wa']:
        lines.append('The customer gave no WhatsApp number: the page has no form.')
    sections = brief_sections(brief)
    if sections:
        lines.append('The sections the director planned, each once, with this id (their order and form are yours): '
                     + ' | '.join(f'id="{s["id"]}" {s.get("name", "")}: {s.get("job", "")}' for s in sections))
    navigation = brief.get('navigation')
    if isinstance(navigation, dict):
        items = ', '.join(f'{i.get("label")} -> {i.get("to")}' for i in navigation.get('items') or () if isinstance(i, dict))
        lines.append(f'Navigation the director intends: {navigation.get("kind")} ({navigation.get("why", "")}). {items}')
    components = [c for c in brief.get('components') or () if isinstance(c, dict)]
    if components:
        lines.append("This site's own components (data-148-part=id): " + ' | '.join(
            f'{c.get("id")}: {c.get("name", "")}, {c.get("job", "")}' + (f' (uses {c["binds"]})' if c.get('binds') else '')
            for c in components))
    motion = brief.get('motion')
    if isinstance(motion, dict):
        lines.append(f'Motion the director intends: {motion.get("intent", "")}. ' + ' | '.join(
            f'{m.get("where")}: {m.get("what")}' for m in motion.get('moments') or () if isinstance(m, dict)))
    planned = {a.get('id'): a for a in brief.get('assets') or () if isinstance(a, dict)}
    pictures = [a for a in assets if a.get('file')]
    if pictures:
        lines.append('The pictures of the site; show every one, large where its place asks, each as '
                     '<img data-148-asset="id" src="file" alt="...">: ' + ' | '.join(
                         f'{a["id"]} = {a.get("marker") or a["file"]} ({(planned.get(a["id"]) or a).get("place", "")}: '
                         f'{a.get("subject") or (planned.get(a["id"]) or {}).get("subject", "")})' for a in pictures))
    if canon.get('pages'):
        from . import free_pages
        lines = free_pages.rules(lines, state, brief)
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
        text = rules_text(self.core.full_page, getattr(self.core, 'site_brief', None), assets_of(self.core))
        data['requirements'].append({'id': REQUIREMENT, 'kind': 'quality', 'mandatory': False, 'text': text})
        spec = ProductSpec.from_dict(data)
        pin(self.core, spec)
        return spec


class FullPageGenerator:
    """The developer, unchanged; it only records the final spec (with every wrapper's criteria) for the manifest."""

    def __init__(self, inner, core):
        self._inner, self._core = inner, core

    def generate(self, spec):
        self._core.full_page.spec = spec
        if self._core.full_page.canon.get('pages'):
            from . import free_pages
            return free_pages.generate(self._inner, spec, self._core.full_page)
        return self._inner.generate(spec)

    def __getattr__(self, item):
        return getattr(self._inner, item)


def record_emblems(record: dict, marks: list) -> None:
    """What the browser saw drawn beside the name: kept in the evidence and the log. It never rejects a page (the owner,
    2027-01-01): which text is the brand is a guess."""
    record['emblem_warnings'] = marks[:MAX_FINDINGS]
    if marks:
        _LOG.warning('SITE_FULL_PAGE_EMBLEM_RECORDED count=%s first=%s', len(marks), marks[0][:200])


class FullPageGate:
    """Around the whole chain: the page's own rules, every round, whatever the chain said (they read the repository only).
    `frozen` is {path: texts it may hold} for the platform's files of a change."""

    def __init__(self, inner, canon: dict, record: dict, frozen=None, platform_files=None, names=None,
                 platform_pictures=None, changed=None, claims=None):
        """`names`: () -> (the section ids of the brief, the pictures [{id, file}], the brief); `platform_pictures`: () ->
        {path: text} of the platform's .svg files; `changed`: page -> findings of a change against the stored site."""
        self._inner, self.canon, self.record = inner, canon, record
        self.frozen, self.platform_files = frozen, platform_files
        self.names, self.platform_pictures, self.changed = names, platform_pictures, changed
        self.claims = claims     # claims.ClaimsReader the product review feeds; None: this chain has no model reviewer
        self.mode = 'block'      # on the instance: the writer's own run (codegen_tools) reads it to run this gate

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        allowed = self.frozen(repository, spec) if self.frozen is not None else {}
        findings = [f'{p} is written by the platform and was changed' for p, texts in sorted(allowed.items())
                    if repository.get(p) not in texts]
        findings += check(repository, self.canon, self.platform_pictures() if self.platform_pictures else None)
        weak = []
        from .render import PAGE
        html = repository.get(PAGE)
        if self.canon.get('pages'):           # what is judged once for the whole site reads every page
            from . import free_pages
            html = free_pages.whole(repository, self.canon)
        if isinstance(html, str) and html.strip():
            sections, assets, brief = self.names() if self.names else ([], [], None)
            findings += name_findings(html, sections, assets, repository)
            if self.changed is not None:
                findings += self.changed(html, repository)
            findings += self.tried(repository, html, report)
            findings += self.claimed(html, report)
            self.record['advice'] = (advice(html, brief) + getattr(self, 'weak', []))[:MAX_FINDINGS]
        self.record['rounds'] = self.record.get('rounds', 0) + 1
        self.record['findings'] = findings[:MAX_FINDINGS]
        if not findings:
            return report
        _LOG.warning('SITE_FULL_PAGE_GATE findings=%s first=%s', len(findings), findings[0][:200])
        failures = tuple(AcceptanceFailure(NOT_VERIFIED_ID, f, 'nothing in the page is to be changed') if f == NOT_READ
                         else AcceptanceFailure(GATE_ID, f, 'change public/index.html') for f in findings[:MAX_FINDINGS])
        if any(f != NOT_READ for f in findings):      # advice alone never sends a page that only was not read back to be changed
            failures += tuple(AcceptanceFailure(GATE_ID, w, 'change public/index.html') for w in getattr(self, 'weak', [])[:2])
        if self.canon.get('pages'):
            from . import free_pages
            failures = free_pages.hinted(self.canon, failures)
        return replace(report, passed=False, failures=tuple(report.failures) + failures)


    def claimed(self, html: str, report) -> list[str]:
        """What the model reviewer read on this very page, as verified by code (claims.py). A page that passed everything
        else and was not read is a finding: never a silent pass."""
        if self.claims is None:      # no reader on this gate: the writer's own run, where the paid review does not run
            self.record['claims'] = {'status': 'NOT_RUN', 'reason': 'no model reviewer on this run'}
            return []
        verdict = self.claims.verdict(html)
        self.record['claims'] = {**self.claims.record,
                                 **({'status': 'NOT_READ'} if verdict is None else {'status': 'READ', 'findings': verdict})}
        if verdict is None:
            if report.passed and self.claims.too_long(html):       # the page's own fault: a shorter page can be read
                return ['the page holds more text than can be read, so its facts could not be checked: shorten it']
            return ['the facts the page states could not be checked against the customer\'s words'] if report.passed else []
        return list(verdict)

    def tried(self, repository, html: str, report) -> list[str]:
        """The controls pressed in a real browser (PROBE_SCRIPT). A page that passed everything else and could not be
        tried is a finding: never a silent pass. Without a sandbox the chain itself says it verified nothing."""
        self.weak = []
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            self.record['controls'] = {'status': 'NOT_RUN', 'reason': 'no sandbox runner'}
            return []
        if self.canon.get('pages'):
            from . import free_pages
            return free_pages.tried(self, repository, report, run)
        from ..verification_verdict import reraise_control
        findings, why, weak, marks = [], '', [], []
        for viewport in PROBE_VIEWPORTS:
            try:
                staged, argv = staged_script(repository, 'full_page_probe', PROBE_SCRIPT, viewport)
                # the declared name, as a file: the sandbox takes no free text as an argument
                staged[DECLARED_NAME] = _sheet(self.canon.get('prompt') or '', ())[0].name or ''
                result = run(staged, argv, f'full-page-{viewport}', profile=BROWSER_PROFILE)
                line = next(x for x in reversed(str(result.get('stdout', '')).splitlines()) if x.startswith(PROBE_MARK))
                answer = json.loads(line[len(PROBE_MARK):])
                got = answer['findings']
                weak += [w for w in answer.get('advice') or () if w not in weak]
                width = PROBE_VIEWPORTS[viewport][0]
                findings += [f'at {width}px: {text}' for text in got]
                marks += [f'at {width}px: {text}' for text in answer.get('recorded') or ()]
            except Exception as exc:      # the sandbox or the script, not the page
                reraise_control(exc)      # a cancel, a deadline or a budget stop ends the build
                why = f'{type(exc).__name__}: {str(exc)[:160]}'
                _LOG.warning('SITE_FULL_PAGE_PROBE_NOT_RUN %s %s', viewport, why)
        self.weak = weak
        record_emblems(self.record, marks)
        self.record['controls'] = {'status': 'NOT_RUN', 'reason': why} if why else {'status': 'RUN', 'findings': len(findings)}
        if why and report.passed:
            findings.append(f'the controls of the page could not be tried in a browser ({why})')
        return findings


def _claims_of(executor, canon: dict, required: bool = True):
    """The claim reader the chain's product review feeds (claims.py). `required` (a build): with no model reviewer it is
    never fed, so no page of that chain passes as checked. A change's chain is the build's own; with no reviewer (no model
    gateway, so no change either) the gate records NOT_RUN."""
    from ..behavior_acceptance import find_in_chain
    from ..product_review import ProductReviewExecutor
    from .claims import ClaimsReader, blocks_of

    def texts(html: str) -> list:
        page = parse(html)
        return blocks_of(page.visible, [*page.said, *page.data_blocks])
    reader = ClaimsReader(texts, lambda: sheet_of(canon)[0].customer)
    if canon.get('pages'):
        from .free_pages import SiteClaims
        reader = SiteClaims(texts, reader.customer_of, canon)
    review = find_in_chain(executor, ProductReviewExecutor)
    if review is None:
        _LOG.warning('SITE_FULL_PAGE_NO_REVIEWER the chain has no model reviewer: what the page claims cannot be checked')
        return reader if required else None
    else:
        review.claims = reader
    return reader


def _whole_page_review(executor) -> None:
    """The reviewers read the whole page, not the first 45,000 characters the preview check prints."""
    from ..behavior_acceptance import find_in_chain
    from ..preview_smoke import PreviewReadyExecutor
    from .render import PAGE
    preview = find_in_chain(executor, PreviewReadyExecutor)
    if preview is not None:
        preview.whole_page = PAGE


def _every_page(executor, canon: dict) -> None:
    """A site of several pages: the served pages the reviewers read, and the screenshots visual QA takes for them, are every
    page of it, whatever OMNI_REVIEW_FULL_PAGE says."""
    if not canon.get('pages'):
        return
    from ..behavior_acceptance import find_in_chain
    from ..preview_smoke import PreviewReadyExecutor
    from ..visual_qa import VisualQAExecutor
    preview = find_in_chain(executor, PreviewReadyExecutor)
    if preview is not None:
        preview.other_pages = tuple(f for _, f, _ in canon['pages'] if f != 'index.html')
    visual = find_in_chain(executor, VisualQAExecutor)
    if visual is not None:
        visual.every_page = True


def _enforce_visual(executor) -> bool:
    from ..behavior_acceptance import find_in_chain
    from ..visual_qa import VisualQAExecutor
    visual = find_in_chain(executor, VisualQAExecutor)
    if visual is None:
        _LOG.warning('SITE_FULL_PAGE_NO_VISUAL_QA the chain has no visual check: its rules are not enforced')
        return False
    visual.extra_enforce = VISUAL_ENFORCED
    visual.swipe_strips = True          # a swipe carousel of links is a design, not a control off the screen
    return True


def screens_delegated(prompt: str) -> bool:
    """The customer left the screens to 148AI (the approved block's delegated line)."""
    delegated = _DELEGATED.search(prompt or '')
    return delegated is not None and 'screens' in re.split(r'[\s,.]+', delegated.group(1))


def install(engine, *, prompt: str, route) -> State:
    """On the owner's full-page build (route reason REASON), before the crew wraps the architect."""
    from ..behavior_acceptance import find_in_chain
    from ..domain_registry import domain_by_slug
    from ..product_review import ProductReviewExecutor
    from . import facts as Fx
    core = getattr(engine, 'core', engine)
    sheet = Fx.fact_sheet(prompt)
    domain = domain_by_slug(route.domain) if route.domain else None
    names = [] if screens_delegated(prompt) else [route.outline_titles[k] for k in route.order or () if k in route.outline_titles]
    canon = canon_of(prompt, wa=wa_url(sheet), year=route.year, domain=domain['slug'] if domain else None)
    from . import free_pages
    pages = free_pages.pages_of_prompt(prompt)
    if pages:
        canon['pages'] = [list(p) for p in pages]
    state = core.full_page = State(prompt, route, sheet, domain, names, canon)
    for holder in ([core] if engine is core else [core, engine]):
        holder.architect = FullPageArchitect(core)
        holder.generator = FullPageGenerator(holder.generator, core)
    state.record['visual_enforced'] = sorted(VISUAL_ENFORCED) if _enforce_visual(core.executor) else []
    review = find_in_chain(core.executor, ProductReviewExecutor)
    core.site_legal_written = {}
    if review is not None:              # the legal page is the platform's: the review does not judge it as the model's
        review.engine_written = lambda: dict(core.site_legal_written)
    _whole_page_review(core.executor)
    _every_page(core.executor, canon)

    def names_of():
        brief = getattr(core, 'site_brief', None)
        return [s['id'] for s in brief_sections(brief)], assets_of(core), brief

    def platform_pictures():
        from ..logo_picker import SITE_FILES
        kit = getattr(core, 'logo_kit_files', None) or {}
        return {path: kit[name].decode('utf-8') for name, path in SITE_FILES.values() if name in kit and path.endswith('.svg')}
    core.executor = FullPageGate(core.executor, canon, state.record, names=names_of, platform_pictures=platform_pictures,
                                 claims=_claims_of(core.executor, canon))
    _LOG.info('SITE_FULL_PAGE installed domain=%s', canon['domain'])
    return state


# ---- a change to a full page -----------------------------------------------------------------------------------------
def is_full_page(repository: dict) -> bool:
    try:
        return json.loads(repository.get('.omni/project.json') or '{}').get('site_route') == MANIFEST_ROUTE
    except (ValueError, AttributeError):
        return False


_PREFIXED = re.compile(r'(?<=[א-ת])[-־](?=[A-Za-z0-9._%+-]+@)')   # "ל-new@...": the Hebrew prefix is no part of the address


def _changed_facts(spans: list[str], scope, extra: tuple, page_text: str) -> list[str]:
    """The facts the page must show after an approved change. An old fact leaves only when the page no longer shows it AND
    the change was read as removing or replacing that very fact (change_allows). A new fact of the change joins when the page
    shows it."""
    out = [s for s in spans if ' '.join(s.split()) in page_text or not scope.may('fact', s)]
    out += [v for v in dict.fromkeys(extra) if v not in out and ' '.join(v.split()) in page_text]
    return out


def site_inventory(site: dict, spans: list[str], wa: str | None, page: str = '') -> dict:
    """What the change's model call is shown of the stored site, and the only things its `allows` may name."""
    brief = (site.get('design') or {}).get('brief') or {}
    names = {s['id']: s.get('name', '') for s in brief_sections(brief)}
    return {'sections': [{'id': i, 'name': names.get(i, '')} for i in (site.get('pages') or [{}])[0].get('sections') or ()],
            'pictures': [{'id': a['id'], 'subject': a.get('subject'), 'alt': a.get('alt'), 'section': _section_of(brief, a['id'])}
                         for a in site.get('assets') or ()],
            'facts': list(spans), 'look': dict((site.get('design') or {}).get('tokens') or {}), 'whatsapp': wa,
            'texts': list(dict.fromkeys(' '.join(t.split()) for t in parse(page).visible)) if page else []}


def _section_of(brief: dict, asset_id: str) -> str | None:
    return next((str(a.get('place') or '').partition('/')[2] or None for a in brief.get('assets') or ()
                 if isinstance(a, dict) and a.get('id') == asset_id), None)


def lost_texts(before: str, html: str, scope) -> list[str]:
    """The delivered site's visible texts the changed page no longer shows, and the change was not read as asking to rewrite
    (change_allows: that very text, a fact inside it, its section, or the WhatsApp number it shows)."""
    old, now = parse(before), parse(html)
    shown = ' '.join(' '.join(now.visible).split())
    digits = [re.sub(r'\D', '', a['which'])[-9:] for a in scope.allows if a['what'] == 'whatsapp' and a['which'] != NO_WHATSAPP]
    facts = [a['which'] for a in scope.allows if a['what'] == 'fact']
    out = []
    for text, (section, _) in zip(old.visible, old.places):
        text = ' '.join(text.split())
        if text in shown or scope.may('text', text) or any(f in text for f in facts) \
                or any(d and d in re.sub(r'\D', '', text) for d in digits) \
                or scope.may('section', old.section_ids.get(section) or ''):
            continue
        out.append(f'the change rewrote or removed the text {text[:80]!r}, which nobody asked to change: keep it as it was')
    return out


def change_findings(html: str, site: dict, scope, files=()) -> list[str]:
    """What a change may not lose: the sections, pictures and design tokens of the site as delivered, unless the change
    request was read as asking for that very thing (change_allows; `scope` None: nothing was asked)."""
    page = parse(html)
    ids = {a.get('id') for _, a in page.tags}
    shown: dict = {}
    for tag, a in page.tags:
        if a.get('data-148-asset'):
            shown.setdefault(a['data-148-asset'], []).append(a.get('src', '') if tag == 'img' else '')
    may = scope.may if scope is not None else (lambda *a: False)
    own = own_standing(html, files)
    brief = (site.get('design') or {}).get('brief') or {}
    out = []
    for sid in (site.get('pages') or [{}])[0].get('sections') or ():
        if sid not in ids and not may('section', sid):
            out.append(f'the change dropped the section id="{sid}" of the site: keep it')
    for asset in site.get('assets') or ():
        ident = asset['id']
        section = _section_of(brief, ident)
        if ident not in shown:
            if not may('picture', ident) and not (section and may('section', section)):
                out.append(f'the change dropped the picture data-148-asset="{ident}": keep it')
        elif asset.get('file') and ident not in own and not may('picture', ident, 'replace') \
                and not any(_same_file(src, asset['file']) for src in shown[ident] if src):
            out.append(f'the change put another picture under data-148-asset="{ident}" (was {asset["file"]}): keep it')
    if scope is not None and getattr(scope, 'before', None):
        out += lost_texts(scope.before, html, scope)[:8]
    now = root_tokens(html)
    for name, value in ((site.get('design') or {}).get('tokens') or {}).items():
        if now.get(name, '').lower() != value.lower() and not may('look', name):
            out.append(f'the change rewrote the design token {name} (was {value}), which nobody asked to change')
    return out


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
    said = followup or ''                  # what the model reads and quotes
    followup = _PREFIXED.sub(' ', said)
    canon = canon_of(stored['prompt'], wa=stored.get('wa'), year=stored.get('year'),
                     domain=stored.get('domain'), changes=[*(stored.get('changes') or ()), followup])
    canon['legal_inputs'] = stored.get('legal_inputs')
    if stored.get('pages'):
        canon['pages'] = stored['pages']
    extra = tuple(Fx.fact_sheet(followup).spans()) + tuple(m.group(0).strip() for m in _MONEY.finditer(followup))
    stored_site = manifest.get('site')
    record = {'schema': MANIFEST_ROUTE, 'rounds': 0}

    def read(answer) -> None:
        canon['wa'] = answer.whatsapp(stored.get('wa'))
        record['change_allows'] = answer.evidence()

    # what may go is the model's reading of the request, verified by code; until the change's classification call answered,
    # nothing may (change_allows)
    before = repository.get(R.PAGE) if isinstance(repository.get(R.PAGE), str) else ''
    if canon.get('pages'):          # the texts a change may not lose are every page's
        from . import free_pages
        before = free_pages.whole(repository, canon)
    scope = Scope(said, site_inventory(stored_site or {}, facts['spans'], stored.get('wa'), before), read)
    scope.before = before

    def written(candidate: dict, spec) -> dict:
        """The platform's files of this candidate."""
        from ..domain_registry import domain_by_slug
        files = {p: repository[p] for p in ('app.py', 'tests/test_site.py', R.SITE_JSON, LEGAL.LEGAL_PAGE, LEGAL.LEGAL_JSON)
                 if p in repository}
        ids = [a.id for a in spec.acceptance] if spec is not None else facts['acceptance_ids']
        plan = json.loads(json.dumps(manifest))
        now = candidate.get(R.PAGE)
        if canon.get('pages') and isinstance(now, str):          # the record, the facts and the legal page are the whole site's
            from . import free_pages
            now = free_pages.whole(candidate, canon)
        if stored_site and isinstance(now, str):
            brief = (stored_site.get('design') or {}).get('brief')
            named = [s['id'] for s in brief_sections(brief)] or [a['id'] for t, a in parse(now).tags
                                                                  if t == 'section' and a.get('id')]
            kept = {a['id']: a for a in stored_site.get('assets') or ()}
            plan['site'] = {**stored_site,
                            'pages': [{**stored_site['pages'][0], 'sections': named}],
                            'functions': functions_of(canon),
                            'design': {**stored_site['design'], 'tokens': root_tokens(now)},
                            'assets': asset_records(candidate, now, brief, [
                                {k: v for k, v in a.items() if k != 'sha256'} for a in kept.values()
                                if a['file'] in candidate])}
            if canon.get('pages'):
                plan['site']['pages'] = stored_site['pages']
        for entry in [*plan.get('verify', ()), *plan['web_saas_acceptance']['personas'][0]['steps']]:
            entry['acceptance_ids'] = ids
        files['.omni/project.json'] = json.dumps(plan, ensure_ascii=False, indent=1) + '\n'
        page = candidate.get(R.PAGE) if isinstance(candidate.get(R.PAGE), str) else ''
        if canon.get('pages') and page:
            from . import free_pages
            page = free_pages.legal_text(candidate, canon)
        shown = ' '.join(' '.join(parse(page).visible).split())
        spans = _changed_facts(facts['spans'], scope, extra, shown)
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
            out[R.PAGE] = _with_csp(_with_hooks(page, canon))
        if canon.get('pages'):
            from . import free_pages
            free_pages.restitch(out, canon)
        return out

    def frozen(candidate: dict, spec) -> dict:
        files = written(candidate, spec)
        return {p: (files[p], repository.get(p)) for p in files}

    if repository.get('app.py') != R.APP_PY:
        _LOG.warning('SITE_FULL_PAGE_SERVER_DIFFERS the stored server is an earlier version of the platform\'s')
    _enforce_visual(executor)
    _whole_page_review(executor)
    _every_page(executor, canon)
    pictures = {p: t for p, t in repository.items() if p.lower().endswith('.svg') and isinstance(t, str)}
    changed = (lambda html, files: change_findings(html, stored_site, scope, files)) if stored_site else None
    gate = FullPageGate(executor, canon, record, frozen, platform_files, platform_pictures=lambda: pictures, changed=changed,
                        claims=_claims_of(executor, canon, required=False))
    gate.scope = scope
    return gate


def scope_the_classifier(executor, classifier) -> None:
    """The change's classification call also reads what may go (change_allows.SYSTEM); nothing for any other build."""
    if isinstance(executor, FullPageGate):
        classifier.scope = executor.scope


def platform_files_of(executor):
    """What the modification engine applies to each candidate; None for every build but a guarded full page."""
    return executor.platform_files if isinstance(executor, FullPageGate) else None


# ---- the controls, pressed ------------------------------------------------------------------------------------------
# Runs inside the sandbox; argv[1] = 'mobile' or 'desktop'. Free of omni_prod imports.
# text cut by the edge of the screen: the boxes of its glyphs (a Range) against the width. A sideways strip the visitor scrolls,
# decoration and screen-reader-only text are not counted. A box wholly off the screen is not counted either (a skip link).
CUT_JS = r"""(width) => { const out = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  text: for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const own = node.textContent.trim(), el = node.parentElement;
    if (!own || el.closest('[aria-hidden="true"], [hidden], script, style, noscript, svg, details:not([open])')) continue;
    if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    for (let e = el; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
      const style = getComputedStyle(e), box = e.getBoundingClientRect();
      if (/auto|scroll/.test(style.overflowX) && e.scrollWidth > e.clientWidth + 1) continue text;
      if (style.clipPath !== 'none' || (style.overflow === 'hidden' && box.width <= 2)) continue text; }
    const range = document.createRange(); range.selectNodeContents(node);
    for (const r of range.getClientRects()) {
      const over = Math.max(r.left < -2 && r.right > 2 ? -r.left : 0, r.right > width + 2 && r.left < width - 2 ? r.right - width : 0);
      if (over) { out.push([own.slice(0, 30), Math.round(over)]); continue text; } } }
  return out.slice(0, 4); }"""
# text against what is painted behind it (WCAG's ratio). Text over a picture or a gradient is not measured here: the look
# review judges it. Under 3:1 refuses; from 3 to 4.5 on text of normal size is advice.
# What is painted behind a text is not always an ancestor's background (a dark sibling or ::before layer, a fixed photo, an
# outline), so a text the styles call unreadable is only a candidate: PROBE_SCRIPT scrolls it into view and measures it (PAINTED_JS).
CONTRAST_JS = r"""() => { const low = [], weak = []; let k = 0;
  const pixel = document.createElement('canvas'); pixel.width = pixel.height = 1;
  const ctx = pixel.getContext('2d', {willReadFrequently: true});
  const rgba = (css) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = css; ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3]));
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const pictures = [...document.querySelectorAll('img, video, canvas, picture, iframe')].filter(e => e.checkVisibility())
    .map(e => e.getBoundingClientRect());
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  text: for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const own = node.textContent.trim(), el = node.parentElement;
    if (own.length < 2 || el.closest('[aria-hidden="true"], [hidden], [disabled], [aria-disabled="true"], script, style, noscript, svg, details:not([open])')) continue;
    if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    if (pictures.some(p => p.left < r.right && p.right > r.left && p.top < r.bottom && p.bottom > r.top)) continue;
    const layers = []; let opaque = false;
    for (let e = el; e && !opaque; e = e.parentElement) {
      const style = getComputedStyle(e);
      if (style.backgroundImage !== 'none') continue text;
      for (const pseudo of ['::before', '::after']) if (getComputedStyle(e, pseudo).backgroundImage !== 'none') continue text;
      const colour = rgba(style.backgroundColor);
      if (colour[3] > 0) { layers.push(colour); opaque = colour[3] >= 0.99; }
    }
    let back = [255, 255, 255];
    for (const layer of layers.reverse()) back = over(layer, back);
    const style = getComputedStyle(el), ink = over(rgba(style.color), back);
    const a = lum(ink), b = lum(back), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const size = parseFloat(style.fontSize), large = size >= 24 || (size >= 18.66 && parseInt(style.fontWeight) >= 700);
    if (ratio < 3) { el.setAttribute('data-148-low', String(k));
      low.push({k: k++, text: own.slice(0, 30), ratio: ratio.toFixed(1), large, ink: 'rgb(' + ink.map(Math.round).join(',') + ')',
                outline: large && parseFloat(style.webkitTextStrokeWidth || '0') >= 1}); }
    else if (ratio < 4.5 && !large) weak.push([own.slice(0, 30), ratio.toFixed(1)]);
  }
  return {low, weak: weak.slice(0, 4)}; }"""
# the box of an element's own text, brought to the middle of the screen; null when it cannot be photographed
BOX_JS = r"""e => { e.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  const boxes = [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim()).flatMap(n => {
    const g = document.createRange(); g.selectNodeContents(n); return [...g.getClientRects()]; });
  const left = Math.max(0, Math.min(...boxes.map(r => r.left))), top = Math.max(0, Math.min(...boxes.map(r => r.top)));
  const right = Math.min(innerWidth, Math.max(...boxes.map(r => r.right))), bottom = Math.min(innerHeight, Math.max(...boxes.map(r => r.bottom)));
  return right - left >= 4 && bottom - top >= 4 ? {x: left, y: top, width: right - left, height: bottom - top} : null; }"""
HIDE_INK_JS = r"""e => { const was = e.getAttribute('style');
  for (const p of ['color', '-webkit-text-fill-color', '-webkit-text-stroke-color']) e.style.setProperty(p, 'transparent', 'important');
  e.style.setProperty('text-shadow', 'none', 'important'); return was; }"""
# two pictures of the box, with the ink and without. A text that changes under 1 percent of it is covered or paints nothing.
# `seen`: the contrast of the painted strokes against what is under them; `back`: of the ink against what is behind it, all but
# the worst tenth. An outlined heading is judged by its strokes alone: its fill may be the colour of the page.
PAINTED_JS = r"""async ([shown, hidden, ink, outline]) => {
  const read = async (png) => { const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0); return g.getImageData(0, 0, c.width, c.height).data; };
  const a = await read(shown), b = await read(hidden);
  const lum = (r, gg, bb) => [r, gg, bb].map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const ratio = (x, y) => (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  const own = lum(...ink.match(/[\d.]+/g).slice(0, 3).map(Number)), seen = [], back = [];
  for (let i = 0; i < a.length; i += 4) { const under = lum(b[i], b[i + 1], b[i + 2]);
    back.push(ratio(own, under));
    if (Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]), Math.abs(a[i + 2] - b[i + 2])) > 8)
      seen.push(ratio(lum(a[i], a[i + 1], a[i + 2]), under)); }
  if (seen.length < back.length / 100) return 1;
  seen.sort((x, y) => x - y); back.sort((x, y) => x - y);
  const strokes = seen[Math.floor(seen.length * 0.9)];
  return outline ? strokes : Math.min(strokes, back[Math.floor(back.length / 10)]); }"""
PAINTED_MAX = 24          # candidates measured on one width; past it the styles' own verdict stands
# ---- what the page does once its scripts run ----------------------------------------------------------------------------
# Where a script sends the visitor is read from the browser itself, never from its source: every navigation is observed (the
# Navigation API sees a computed `location`, Reflect.set, a.host and an inserted meta refresh alike), stopped and reported,
# unless it is an address the page's own HTML holds. Timers are run forward, so a delayed one is seen too.
WATCH_JS = r"""(() => { const n = window.navigation; const say = (u) => window.__148nav && window.__148nav(String(u));
  window.open = (u) => { say(u || 'a new window'); return null; };
  if (n) n.addEventListener('navigate', (e) => { const u = e.destination.url;
    if (u.split('#')[0] !== location.href.split('#')[0]) { e.preventDefault(); say(u); } }); })()"""
ADDRESSES_JS = r"""() => [...document.querySelectorAll('a[href], area[href]')].map(a => a.href)
  .concat([...document.querySelectorAll('form[action]')].map(f => f.action),
          [...document.querySelectorAll('[formaction]')].map(f => f.formAction))"""
FORMS_JS = r"""() => [...document.querySelectorAll('form[action]')].filter(f => f.method === 'get').map(f => f.action)"""
STATIC_TEXT_JS = r"""() => [...document.querySelectorAll('*')].filter(e => !e.closest('script, style')).map(e => [...e.childNodes].filter(n => n.nodeType === 3)
  .map(n => n.textContent).join(' ') + ' ' + [...e.attributes].map(a => a.value).join(' ')).join(' ') + ' '"""
SEEN_JS = r"""() => { const out = []; const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const el = node.parentElement, own = node.textContent.trim();
    if (!own || el.closest('script, style, noscript, template') || !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    if (/[\u05d0-\u05ea]|[₪$€]\s*\d|\d\s*[₪$€]|\d[\d\-\s]{6,}\d/.test(own)) out.push(own);
  }
  return out.slice(0, 600); }"""
# ---- what a phone screen does to a number, a name and words on a picture -----------------------------------------------------
PHONES_JS = r"""() => { const out = []; const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const el = node.parentElement;
    if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    for (const m of node.textContent.matchAll(/(?:\+972|\b0)(?:[\s\-().\/]*\d){8,9}/g)) {
      const range = document.createRange(); range.setStart(node, m.index); range.setEnd(node, m.index + m[0].length);
      const boxes = [...range.getClientRects()].filter(r => r.width > 0);
      if (boxes.some(r => Math.abs(r.top - boxes[0].top) > boxes[0].height / 2)) out.push(m[0]);
    }
  }
  return out.slice(0, 3); }"""
NAME_JS = r"""() => { const head = document.querySelector('[data-148-part="header"]') || document.querySelector('header'); if (!head) return null;
  const seen = (e) => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  let el = head.querySelector('[data-148-brand]');
  if (!el) { const walk = document.createTreeWalker(head, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node && !el; node = walk.nextNode()) {
      const at = node.parentElement;
      if (node.textContent.trim().length > 1 && seen(at) && !at.closest('button, nav, [role="dialog"], [data-148-panel]')) el = at; } }
  if (!el || !seen(el)) return null;
  const range = document.createRange(); range.selectNodeContents(el);
  const boxes = [...range.getClientRects()].filter(r => r.width > 1 && r.height > 8);
  if (!boxes.length || !boxes.some(r => r.top > boxes[0].bottom - 2)) return null;
  const was = el.style.whiteSpace; el.style.whiteSpace = 'nowrap';
  const wide = el.scrollWidth; el.style.whiteSpace = was;
  return wide <= head.clientWidth * 0.7 ? el.textContent.trim().slice(0, 40) : null; }"""
# a mark drawn by code beside the business name in the header (2026-12-30: "no code-drawn pictures"): an svg or canvas of any
# size, a CSS shape, an emoji. The lockup is the name, its link or wrapper, and what stands right beside it; buttons, menus and
# links of their own are not part of it. An <img> (the customer's logo file) is not judged here.
EMBLEM_JS = r"""(name) => { const head = document.querySelector('[data-148-part="header"]') || document.querySelector('header'); if (!head) return null;
  const seen = (e) => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const OTHER = 'a, button, nav, input, label, summary, [role="button"], [role="dialog"], [data-148-panel]';
  const PICTOGRAPH = /\p{Extended_Pictographic}|[\u25A0-\u27BF]/u;
  const typed = new Set([...'\u00A9\u00AE\u2122\uFE0F\u200D', ...(name || '')]);
  // a strip before the name (a phone, a rating) is not the name; a node holding only words of the declared name is a part of it
  const words = (t) => [...t].filter(c => typed.has(c) || !PICTOGRAPH.test(c)).join('').replace(/\s+/g, ' ').trim();
  const full = (' ' + (name || '') + ' ').toLowerCase();                          // NOGA is Noga
  const part = (t) => { const w = words(t).toLowerCase(); return !!name && /\p{L}/u.test(w) && full.includes(' ' + w + ' '); };
  const whole = (t) => !!name && (' ' + words(t) + ' ').toLowerCase().includes(full);
  const reading = (t) => /\d[\d\s().+-]{5,}\d|\d[.,]\d|\d\s*\/\s*5|[\u2605\u2B50]{3}/u.test(t) || (/[\u2605\u2606\u2B50]/u.test(t) && /\d/.test(t));  // a phone, a rating
  const aside = 'button, nav, label, summary, [role="dialog"], [data-148-panel], svg';
  let el = head.querySelector('[data-148-brand]');
  if (!el) { const walk = document.createTreeWalker(head, NodeFilter.SHOW_TEXT), texts = [];
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const at = node.parentElement;
      if (node.textContent.trim().length > 1 && seen(at) && !at.closest(aside)) texts.push(node); }
    const logos = [...head.querySelectorAll('img[alt]')].filter(i => i.alt.trim() && seen(i) && !i.closest(aside));
    // the brand: a text that reads as the declared name, else a logo file, else the first text that is words and no phone or rating
    const named = texts.find(n => part(n.textContent)) || texts.find(n => whole(n.textContent));
    const logo = !named && (logos.find(i => part(i.alt) || whole(i.alt)) || logos.find(i => i.parentElement === head || !reading(i.parentElement.textContent)));
    const first = named || (!logo && texts.find(n => /\p{L}/u.test(n.textContent) && !reading(n.textContent)));
    el = logo || (first ? first.parentElement : null); }
  if (!el) return null;
  const inner = el.closest('a') || el;
  let box = inner;
  const up = box.parentElement;
  if (up && up !== head && head.contains(up) && ![...up.querySelectorAll(OTHER)].some(x => x !== box && !box.contains(x))) box = up;
  // a strip with words of its own (a phone, a status) keeps its icon: it is not part of the lockup
  const said = (s) => { const walk = document.createTreeWalker(s, NodeFilter.SHOW_TEXT); let out = '';
    for (let n = walk.nextNode(); n; n = walk.nextNode()) if (!n.parentElement.closest('svg')) out += ' ' + n.textContent;
    return out.replace(/\s+/g, ' ').trim(); };
  const strip = (s) => !s.contains(el) && !el.contains(s) && (/[\p{L}\p{N}]{2}/u.test(said(s)) || reading(said(s))) && !part(said(s)) && !whole(said(s));
  const beside = [box.previousElementSibling, box.nextElementSibling, ...(box === inner ? [] : box.children)].filter(s => s && strip(s));
  const near = [box, ...box.querySelectorAll('*')];
  for (const side of [box.previousElementSibling, box.nextElementSibling])
    if (side && !side.matches(OTHER) && !side.querySelector(OTHER)) near.push(side, ...side.querySelectorAll('*'));
  const painted = (s) => s.backgroundImage !== 'none' || !/^(transparent|rgba\(.*, 0\))$/.test(s.backgroundColor)
    || (parseFloat(s.borderTopWidth) > 0 && s.borderTopStyle !== 'none' && parseFloat(s.borderLeftWidth) > 0);
  // beside the name a text is a mark only when it is symbols alone; the name's own text holds none at all. The legal signs
  // and the characters of the declared name are type
  const letters = document.createTreeWalker(el, NodeFilter.SHOW_TEXT); let named = null;
  for (let n = letters.nextNode(); n && !named; n = letters.nextNode()) if (/\p{L}/u.test(n.textContent)) named = n;
  // a header that writes the name differently from the declared one still has its own text judged as the name
  const own = (n) => part(n.textContent) || ((!name || el.textContent.includes(name) || !head.textContent.includes(name)) && (n === named || n.parentElement === el));
  const drawn = (t) => [...t].some(c => !typed.has(c) && PICTOGRAPH.test(c));
  const symbol = (t) => !/[\p{L}\p{N}]/u.test(t) && drawn(t);
  for (const e of near) {
    if (beside.some(s => s.contains(e))) continue;
    if (!seen(e) || e.closest('img') || (e.parentElement && e.parentElement.closest('svg'))) continue;
    const tag = e.tagName.toLowerCase(), r = e.getBoundingClientRect(), big = r.width >= 6 && r.height >= 6;
    if ((tag === 'svg' || tag === 'canvas') && big) return 'a <' + tag + '>';
    if (!['img', 'br', 'picture'].includes(tag) && big && !e.textContent.trim() && !e.querySelector('img, svg, canvas') && painted(getComputedStyle(e)))
      return 'a shape drawn by CSS';
    for (const node of e.childNodes) if (node.nodeType === 3 && (own(node) ? drawn : symbol)(node.textContent)) return 'an emoji or symbol character';
    for (const pseudo of ['::before', '::after']) {
      const s = getComputedStyle(e, pseudo);
      if (s.content === 'none' || s.content === 'normal' || s.display === 'none') continue;
      const words = s.content.replace(/^["']|["']$/g, '');
      if (symbol(words) || words.startsWith('url(') || (parseFloat(s.width) >= 6 && parseFloat(s.height) >= 6 && painted(s)))
        return 'a CSS ' + pseudo + ' mark';
    }
  }
  return null; }"""
OVER_JS = r"""() => { const out = []; const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const pictured = (e) => e.tagName === 'IMG' || e.tagName === 'VIDEO' || getComputedStyle(e).backgroundImage.includes('url(');
  const done = new Set(); let k = 0;
  for (let node = walk.nextNode(); node && out.length < 8; node = walk.nextNode()) {
    const el = node.parentElement, own = node.textContent.trim();
    if (own.length < 2 || done.has(el) || el.closest('[aria-hidden="true"], script, style, noscript, svg')) continue;
    if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    const r = range.getClientRects()[0];
    if (!r || r.width < 8 || r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) continue;
    const stack = document.elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    const at = stack.indexOf(el);
    if (at < 0 || !stack.slice(at).some(pictured)) continue;
    done.add(el); el.setAttribute('data-148-over', String(k));
    const style = getComputedStyle(el);
    out.push({k: k++, text: own.slice(0, 30), color: style.color,
              box: {x: r.left, y: r.top, width: r.width, height: r.height}}); }
  return out; }"""
PIXELS_JS = r"""async ([png, color]) => { const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
  const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
  const g = c.getContext('2d'); g.drawImage(img, 0, 0);
  const lum = (r, gg, b) => [r, gg, b].map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const ink = lum(...color.match(/[\d.]+/g).slice(0, 3).map(Number)), px = g.getImageData(0, 0, c.width, c.height).data, all = [];
  for (let i = 0; i < px.length; i += 4) { const back = lum(px[i], px[i + 1], px[i + 2]);
    all.push((Math.max(ink, back) + 0.05) / (Math.min(ink, back) + 0.05)); }
  all.sort((a, b) => a - b);
  return all[Math.floor(all.length / 10)]; }"""
DECLARED_NAME = '.omni/_sandbox/declared_name.txt'
PROBE_SCRIPT = r'''
import base64, json, os, re, subprocess, sys, time, urllib.request
VIEW = %(views)r[sys.argv[1]]
DECLARED = open(%(declared)r, encoding="utf-8").read() if os.path.exists(%(declared)r) else ""
MARK = %(mark)r
MIN_LETTERS = %(letters)d
NARROW = 360
CUT = %(cut)r
CONTRAST = %(contrast)r
BOX = %(box)r
HIDE_INK = %(hide_ink)r
PAINTED = %(painted)r
PAINTED_MAX = %(painted_max)d
WATCH = %(watch)r
ADDRESSES = %(addresses)r
FORMS = %(forms)r
STATIC_TEXT = %(static_text)r
SEEN = %(seen)r
PHONES = %(phones)r
NAME = %(name)r
EMBLEM = %(emblem)r
OVER = %(over)r
PIXELS = %(pixels)r
WEAK = []
RECORDED = []          # warnings for the evidence and the log only: they never reject a page and are not told to the writer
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
FOUND = []
def add(text):
    if text not in FOUND:
        FOUND.append(text)
# the text a visitor can see: not hidden by itself or an ancestor. A panel that opens and a decoration are not counted.
HIDDEN = r"""() => { let letters = 0; const lost = [];
  const seen = (e) => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  for (const el of document.querySelectorAll('body h1, body h2, body h3, body p, body li, body a, body span, body div, body strong, body button, body label')) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (!own || el.closest('[aria-hidden="true"], [role="dialog"], [data-148-panel], [hidden], details:not([open])')) continue;
    if (seen(el)) letters += (own.match(/[\u05d0-\u05ea]/g) || []).length;
    else { let faded = false; for (let e = el; e; e = e.parentElement) if (parseFloat(getComputedStyle(e).opacity) <= 0.05) faded = true;
      if (faded) { el.setAttribute('data-148-lost', String(lost.length)); lost.push(own.slice(0, 40)); } } }
  return {letters, lost}; }"""
# one of those, brought to the middle of the screen: a reveal drawn by CSS from the scroll position shows it there
TO_LOST = r"""k => { const e = document.querySelector('[data-148-lost="' + k + '"]'); if (e) e.scrollIntoView({block: 'center', behavior: 'instant'}); }"""
NOW_SEEN = r"""k => { const e = document.querySelector('[data-148-lost="' + k + '"]');
  if (!e || !e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return -1;
  for (let a = e; a; a = a.parentElement) if (parseFloat(getComputedStyle(a).opacity) <= 0.05) return -1;
  return ([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').match(/[\u05d0-\u05ea]/g) || []).length; }"""
DRAWN = r"""() => [...document.querySelectorAll('svg, canvas')].filter(e => !(e.parentElement && e.parentElement.closest('svg')))
  .map(e => { const r = e.getBoundingClientRect(); return [e.tagName.toLowerCase(), Math.round(r.width), Math.round(r.height)]; })
  .filter(x => x[1] > 64 || x[2] > 64)"""
STATE = r"""(id) => { const p = document.getElementById(id); if (!p) return null;
  const vis = (e) => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const r = p.getBoundingClientRect();
  const across = Math.min(r.right, innerWidth) - Math.max(r.left, 0);
  let fixed = false; for (let e = p; e; e = e.parentElement) if (getComputedStyle(e).position === 'fixed') fixed = true;
  const reachable = [...p.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, [tabindex]:not([tabindex="-1"])')]
    .filter(e => e.getAttribute('tabindex') !== '-1' && !e.closest('[inert]') && e.checkVisibility({checkVisibilityCSS: true})).length;
  return {showing: vis(p) && r.height > 4 && across > 4, reachable, fixed, modal: p.getAttribute('aria-modal') === 'true',
          focusInside: p.contains(document.activeElement), close: !!p.querySelector('[data-148-close]')}; }"""
TOGGLES = r"""() => [...document.querySelectorAll('button[aria-controls][aria-expanded]')].map((b, i) => ({i,
  id: b.getAttribute('aria-controls').split(' ')[0], name: (b.innerText || b.getAttribute('aria-label') || '').trim().slice(0, 30),
  seen: b.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})})).filter(t => t.seen)"""
# every control a visitor can press that the panel pass above did not; a disabled one and the tab already chosen do nothing by right
BUTTONS = r"""() => [...document.querySelectorAll('button, [role="button"], summary')].map((b, i) => ({i, name: (b.innerText || b.getAttribute('aria-label') || '').trim().slice(0, 30),
  id: (b.getAttribute('aria-controls') || '').split(' ')[0],
  plain: !(b.hasAttribute('aria-controls') && b.hasAttribute('aria-expanded')) && !b.hasAttribute('data-148-close') && !(b.closest('form') && b.type === 'submit')
    && !b.disabled && !b.matches('[aria-disabled="true"], [aria-selected="true"], [aria-pressed="true"], [aria-current]:not([aria-current="false"])'),
  seen: b.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})})).filter(b => b.plain && b.seen)"""
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("OMNI_CHROMIUM", "/usr/bin/chromium"),
                                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    def context(**more):
        ctx = browser.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, is_mobile=VIEW[2], has_touch=VIEW[2],
                                  locale="he-IL", **more)
        ctx.set_default_timeout(4000)
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
        return ctx
    def opened(ctx):
        page = ctx.new_page()
        page.goto(base, wait_until="load", timeout=15000)
        page.wait_for_timeout(300)
        return page
    def hidden(page):
        got = page.evaluate(HIDDEN)
        still_lost = got["lost"][40:]
        for k, text in enumerate(got["lost"][:40]):
            page.evaluate(TO_LOST, k)
            page.wait_for_timeout(120)
            letters = page.evaluate(NOW_SEEN, k)
            if letters < 0:
                still_lost.append(text)
            else:
                got["letters"] += letters
        got["lost"] = still_lost
        page.evaluate("document.querySelectorAll('[data-148-lost]').forEach(e => e.removeAttribute('data-148-lost'))")
        return got
    def painted_ratio(page, item):
        try:
            mine = page.locator("[data-148-low='%%d']" %% item["k"])
            box = mine.evaluate(BOX)
            if box is None:
                return None
            page.wait_for_timeout(120)
            box = mine.evaluate(BOX)
            shown = base64.b64encode(page.screenshot(clip=box, animations="disabled")).decode()
            was = mine.evaluate(HIDE_INK)
            under = base64.b64encode(page.screenshot(clip=box, animations="disabled")).decode()
            mine.evaluate("(e, was) => was === null ? e.removeAttribute('style') : e.setAttribute('style', was)", was)
            return page.evaluate(PAINTED, [shown, under, item["ink"], item["outline"]])
        except Exception:      # not measured: the styles' own verdict stands
            return None
    plain = context(java_script_enabled=False)
    page = opened(plain)
    page.wait_for_timeout(1500)
    got = hidden(page)
    if got["letters"] < MIN_LETTERS or got["lost"]:
        add("without JavaScript the page does not show its content (%%d Hebrew letters visible; hidden: %%s)" %% (got["letters"], "; ".join(got["lost"][:3])))
    written = set(page.evaluate(ADDRESSES))
    forms = set(page.evaluate(FORMS))     # a GET form carries its fields in the query: the written action is what counts
    static = "".join(page.evaluate(STATIC_TEXT).split())
    plain.close()
    still = context(reduced_motion="reduce")
    page = opened(still)
    height = page.evaluate("document.documentElement.scrollHeight")
    for n in range(min(40, height // (VIEW[1] // 2) + 1)):
        page.evaluate("y => window.scrollTo({top: y, behavior: 'instant'})", n * (VIEW[1] // 2))
        page.wait_for_timeout(60)
    page.wait_for_timeout(1500)
    painted = page.evaluate(CONTRAST)
    unread = 0
    for n, item in enumerate(painted["low"]):
        if unread >= 4:
            break
        ratio = painted_ratio(page, item) if n < PAINTED_MAX else None
        if ratio is not None and ratio >= 3:
            if ratio < 4.5 and not item["large"]:
                painted["weak"].append([item["text"], "%%.1f" %% ratio])
            continue
        unread += 1
        add("text that cannot be read: %%r has a contrast of %%s:1 against what is behind it (at least 4.5:1)"
            %% (item["text"], item["ratio"] if ratio is None else "%%.1f" %% ratio))
    WEAK.extend("low contrast %%s:1 on %%r: raise it to 4.5:1" %% (ratio, text) for text, ratio in painted["weak"])
    lost = hidden(page)["lost"]
    if lost:
        add("with reduced motion some content stays invisible: %%s" %% "; ".join(lost[:3]))
    for width in ([VIEW[0], NARROW] if VIEW[2] else [VIEW[0]]):
        if width != VIEW[0]:
            page.set_viewport_size({"width": width, "height": VIEW[1]})
            page.wait_for_timeout(400)
        page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
        for text, over in page.evaluate(CUT, width):
            add("text is cut by the edge of a %%dpx screen: %%r runs %%dpx past it (size headings so the longest word fits at 360px, "
                "in the fallback font too)" %% (width, text, over))
        for number in page.evaluate(PHONES):
            add("on a %%dpx screen the phone number %%r breaks over two lines (white-space:nowrap on the number)" %% (width, number))
        mark = page.evaluate(EMBLEM, DECLARED)
        if mark:      # record only (the owner, 2027-01-01): the brand is guessed, a strip or a menu text can be taken for it
            RECORDED.append("on a %%dpx screen the header seems to draw %%s beside the business name (a guess at which text is the "
                            "brand; recorded only)" %% (width, mark))
        name = page.evaluate(NAME)
        if name:
            add("on a %%dpx screen the header breaks the business name %%r over two lines although it fits on one" %% (width, name))
        for item in page.evaluate(OVER):
            mine = page.locator("[data-148-over='%%d']" %% item["k"])
            was = mine.get_attribute("style")
            mine.evaluate("e => { e.style.setProperty('color', 'transparent', 'important'); e.style.setProperty('-webkit-text-fill-color', 'transparent', 'important'); }")
            shot = base64.b64encode(page.screenshot(clip=item["box"], animations="disabled")).decode()
            mine.evaluate("(e, was) => was === null ? e.removeAttribute('style') : e.setAttribute('style', was)", was)
            ratio = page.evaluate(PIXELS, [shot, item["color"]])
            if ratio < 3:
                add("text on a picture cannot be read: %%r has a contrast of %%.1f:1 on the first screen (put a shade behind the words)"
                    %% (item["text"], ratio))
            elif ratio < 4.5:
                WEAK.append("low contrast %%.1f:1 on %%r over a picture: deepen the shade behind it" %% (ratio, item["text"]))
    for tag, w, h in page.evaluate(DRAWN):
        add("a picture drawn by code: a <%%s> shown at %%dx%%d (only an icon, at most 64px, may be drawn)" %% (tag, w, h))
    still.close()

    left = []
    watched = context()
    watched.expose_function("__148nav", lambda url: left.append(url))
    watched.add_init_script(WATCH)
    watched.on("request", lambda r: None if r.url.startswith((base, "data:", "blob:")) or r.is_navigation_request() else
               (None if re.match(r"https://fonts\.(googleapis|gstatic)\.com/", r.url) else left.append(r.url)))
    page = watched.new_page()
    page.clock.install()
    page.goto(base, wait_until="load", timeout=15000)
    height = page.evaluate("document.documentElement.scrollHeight")
    for n in range(min(40, height // (VIEW[1] // 2) + 1)):
        page.evaluate("y => window.scrollTo({top: y, behavior: 'instant'})", n * (VIEW[1] // 2))
    for _ in range(2):
        page.clock.fast_forward(600000)
    page.evaluate("""() => [...document.querySelectorAll('a, button, [role="button"], summary, img, h1, p, main, body')].slice(0, 300)
      .forEach(e => e.click())""")
    page.clock.fast_forward(600000)
    for address in page.evaluate(ADDRESSES):
        if address not in written:
            add("a script rewrites where a link or a form leads, to %%r: write every address in the HTML" %% address[:80])
    added = [t for t in page.evaluate(SEEN) if "".join(t.split()) not in static]
    if added:
        add("a script puts words on the page that its HTML does not hold (%%r): write every word in the HTML; scripts only show "
            "and hide it" %% added[0][:60])
    page.wait_for_timeout(300)
    for url in left:
        if url not in written and not url.startswith(base) and url.split("?")[0] not in forms:
            add("the page tries to go to or fetch %%r on its own: a visitor is sent only where the HTML's own links lead" %% url[:80])
    watched.close()
    if any("on its own" in f for f in FOUND):     # a click leaves this page: the presses below would find no buttons and crash
        browser.close()
        srv.terminate()
        print(MARK + json.dumps({"findings": FOUND[:12], "advice": WEAK[:4], "recorded": RECORDED[:4]}, ensure_ascii=False), flush=True)
        sys.exit(0)

    ctx = context()
    def state(page, ident):
        return page.evaluate(STATE, ident)
    def expanded(button):
        return button.get_attribute("aria-expanded") == "true"
    def press(button, what):
        try:
            button.click()
            return True
        except Exception:
            add("%%s cannot be pressed: something covers it or it is off the screen" %% what)
            return False
    page = opened(ctx)
    done = set()
    for t in page.evaluate(TOGGLES)[:12]:
        if t["id"] in done:                        # a second button of one panel: it must open it too
            page = opened(ctx)
            other = page.locator("button[aria-controls][aria-expanded]").nth(t["i"])
            other.scroll_into_view_if_needed()
            if not (state(page, t["id"]) or {}).get("showing") and press(other, "the button %%r" %% t["name"]):
                page.wait_for_timeout(800)
                if not (state(page, t["id"]) or {}).get("showing"):
                    add("the button %%r does not open the panel #%%s it names" %% (t["name"], t["id"]))
            continue
        done.add(t["id"])
        page = opened(ctx)
        button = page.locator("button[aria-controls][aria-expanded]").nth(t["i"])
        what = "the button %%r of the panel #%%s" %% (t["name"], t["id"])
        start = state(page, t["id"])
        if start is None:
            add("%%s names no element of the page" %% what)
            continue
        if expanded(button):                       # open from the start (an accordion): it must close
            if press(button, what):
                page.wait_for_timeout(800)
                if expanded(button) or state(page, t["id"])["showing"]:
                    add("%%s does not close what it controls" %% what)
            continue
        if start["showing"]:
            add("the panel #%%s is on the screen while its button says it is closed" %% t["id"])
            continue
        if start["reachable"]:
            add("the closed panel #%%s still takes keyboard focus: hide it with visibility:hidden or inert" %% t["id"])
        button.scroll_into_view_if_needed()
        if not press(button, what):
            continue
        page.wait_for_timeout(800)
        now = state(page, t["id"])
        if not (expanded(button) and now["showing"]):
            add("%%s does not open it" %% what)
            continue
        if now["fixed"]:
            if now["modal"]:
                if not now["focusInside"]:
                    add("the dialog #%%s opens and focus does not move into it" %% t["id"])
                for _ in range(12):
                    page.keyboard.press("Tab")
                    if not state(page, t["id"])["focusInside"]:
                        add("Tab leaves the open dialog #%%s" %% t["id"])
                        break
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
            if expanded(button) or state(page, t["id"])["showing"]:
                add("Escape does not close the panel #%%s" %% t["id"])
                continue
            if not button.evaluate("b => document.activeElement === b"):
                add("after the panel #%%s closes, focus does not return to its button" %% t["id"])
            if not press(button, what):
                continue
            page.wait_for_timeout(800)
            if now["close"]:
                closer = page.locator("#" + t["id"] + " [data-148-close]").first
                if not press(closer, "the close button of #%%s" %% t["id"]):
                    continue
            elif VIEW[2]:
                add("the panel #%%s has no close button (data-148-close)" %% t["id"])
                continue
            elif not press(button, what):
                continue
        elif not press(button, what):
            continue
        page.wait_for_timeout(800)
        if expanded(button) or state(page, t["id"])["showing"]:
            add("the panel #%%s does not close" %% t["id"])

    page = opened(ctx)
    for b in page.evaluate(BUTTONS)[:20]:
        page = opened(ctx)
        popups = []
        page.on("popup", lambda popup: popups.append(popup))
        button = page.locator('button, [role="button"], summary').nth(b["i"])
        what = "the button %%r" %% b["name"]
        button.scroll_into_view_if_needed()
        page.wait_for_timeout(700)
        button.focus()
        page.evaluate("""() => { window.__changes = 0; new MutationObserver(m => window.__changes += m.length)
          .observe(document.documentElement, {subtree: true, childList: true, attributes: true, characterData: true});
          window.__at = [scrollX, scrollY, location.href];
          window.__scrolls = 0; addEventListener('scroll', () => window.__scrolls++, true); }""")
        button.evaluate("b => { window.__pressed = b; }")
        named = state(page, b["id"]) if b["id"] else None
        if not press(button, what):
            continue
        page.wait_for_timeout(700)
        if popups:
            add("%%s opens a window" %% what)
        if page.url.split("#")[0] != base:
            add("%%s leaves the page" %% what)
            continue
        if named is not None and not named["showing"]:        # it names a panel that is closed: the panel must appear
            if not (state(page, b["id"]) or {}).get("showing"):
                add("%%s does not open the panel #%%s it names (a dead button)" %% (what, b["id"]))
        elif not popups and not page.evaluate("""() => window.__changes > 0 || window.__scrolls > 0 || location.href !== window.__at[2]
            || (document.activeElement !== document.body && document.activeElement !== window.__pressed)"""):
            add("%%s does nothing when pressed (a dead button)" %% what)
    browser.close()
srv.terminate()
print(MARK + json.dumps({"findings": FOUND[:12], "advice": WEAK[:4], "recorded": RECORDED[:4]}, ensure_ascii=False), flush=True)
''' % {'views': PROBE_VIEWPORTS, 'mark': PROBE_MARK, 'letters': MIN_HEBREW_LETTERS, 'cut': CUT_JS, 'contrast': CONTRAST_JS,
       'box': BOX_JS, 'hide_ink': HIDE_INK_JS, 'painted': PAINTED_JS, 'painted_max': PAINTED_MAX,
       'watch': WATCH_JS, 'addresses': ADDRESSES_JS, 'forms': FORMS_JS, 'static_text': STATIC_TEXT_JS, 'seen': SEEN_JS, 'phones': PHONES_JS,
       'name': NAME_JS, 'over': OVER_JS, 'pixels': PIXELS_JS, 'emblem': EMBLEM_JS,
       'declared': DECLARED_NAME}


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
