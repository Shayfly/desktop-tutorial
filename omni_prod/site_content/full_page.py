"""A content site built as one whole page by the developer model, for the OWNER's account only.

The library route (site_content) renders every content site from one section library. Here, where that route would have
taken the build, the code builder writes the page itself (OMNI_SITE_FULL_PAGE=off|owner, default off; the crew's
director and reviewer are required, site_content.full_page_on). What the platform keeps:

  * the server, its tests and the manifest are the library's own GET-only ones (render.APP_PY, TEST_SITE,
    project_json), written over whatever the model wrote, after every generation and repair (FullPageTransform);
  * the legal page is the platform's (legal.files), from the rendered home page;
  * gate-FULL_PAGE (check()) judges the page against the customer's own words: Hebrew and right to left, a mobile
    viewport, text that exists without JavaScript, no number, money, percent, year, count or e-mail the customer never
    wrote, forms only as a GET to the customer's WhatsApp, no network code, frames or eval, and no external style or font
    but Google Fonts. The visual rules of VISUAL_ENFORCED block on this route only.

The manifest says site_route 'full_page/1'; a modification of such a version applies the same gate (guard_modification).
"""
from __future__ import annotations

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
REQUIREMENT = 'FULL-PAGE-RULES'
GATE_ID = 'gate-FULL_PAGE'
# blocking on this route whatever OMNI_VISUAL_QA_ENFORCE says (visual_qa.RULES); every other build is as it was
VISUAL_ENFORCED = frozenset({'no_mobile_viewport', 'h_overflow', 'offscreen_control', 'overlap', 'float_overlap',
                             'unlabelled_field', 'unnamed_control', 'rtl_mismatch'})
MIN_HEBREW_LETTERS = 100
GOOGLE_FONT_HOSTS = ('fonts.googleapis.com', 'fonts.gstatic.com')
MAX_FINDINGS = 20

_HEBREW = re.compile(r'[א-ת]')
_EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
_IMAGE_NAME = re.compile(r'\.(?:png|jpe?g|webp|gif|svg)$', re.I)
_NETWORK = re.compile(r'\bfetch\s*\(|\bXMLHttpRequest\b|\bsendBeacon\b|\bWebSocket\b|\bEventSource\b|\beval\s*\(|'
                      r'\bnew\s+Function\b|\bFunction\s*\(\s*["\'`]|\bimport\s*\(')
_CSS_URL = re.compile(r'(?:url\(\s*|@import\s+)["\']?\s*((?:https?:)?//[^"\')\s;]+)', re.I)
_ENUMERATOR = re.compile(r'^\s*(?:0[1-9]|[1-9][.)])\s*$')       # a list's own numbering, alone in its element
_CURRENCY = r'(?:₪|\$|€|ש["״]ח|שקל(?:ים)?)'
_MONEY = re.compile(rf'{_CURRENCY}\s*(\d[\d,.]*\d|\d)|(\d[\d,.]*\d|\d)\s*{_CURRENCY}')
_PERCENT = re.compile(r'(\d[\d,.]*\d|\d)\s*(?:%|אחוז)')
_NUMBER_DATA = re.compile(r'^data-[\w-]*(?:count|target|value|number|num|end|to)$', re.I)
_HTML_TAG = re.compile(r'<html\b([^>]*)>', re.I)
_LANG_DIR = re.compile(r'\s+(?:lang|dir)\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', re.I)


# ---- what the customer wrote -----------------------------------------------------------------------------------------
def canon_of(text: str, *, wa: str | None, year: str, domain: str | None, extra: dict | None = None) -> dict:
    """What the page may state, read from the customer's own words (`text`); `extra` is a canon to widen."""
    base = extra or {}
    found = N.mentions(text)
    return {'numbers': sorted(set(base.get('numbers') or ()) | {m.value for m in found if m.value is not None}),
            'vague': sorted(set(base.get('vague') or ()) | {m.text for m in found if m.value is None}),
            'money': sorted(set(base.get('money') or ()) | {N.norm_number(a or b) for a, b in _MONEY.findall(text)}),
            'percent': sorted(set(base.get('percent') or ()) | {N.norm_number(a) for a in _PERCENT.findall(text)}),
            'emails': sorted(set(base.get('emails') or ()) | {e.lower() for e in _EMAIL.findall(text)}),
            'wa': wa, 'year': year, 'domain': domain}


def customer_words(sheet, prompt: str) -> str:
    from . import facts as Fx
    return '\n'.join([Fx.customer_text(prompt), *sheet.spans(), *(sheet.name_candidates or ()), sheet.name or ''])


def wa_url(sheet) -> str | None:
    from .. import section_library as L
    return L.wa(sheet.whatsapp) if sheet.whatsapp else None


# ---- the page --------------------------------------------------------------------------------------------------------
class _Page(HTMLParser):
    VOID = ('area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.visible: list[str] = []            # the body's text nodes, scripts, styles and noscript left out
        self.said: list[str] = []               # everything else a visitor or a search engine reads
        self.scripts: list[str] = []
        self.styles: list[str] = []
        self.forms: list[dict] = []
        self._inside: list[str] = []
        self._body = False
        self._form = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or '') for k, v in attrs}
        self.tags.append((tag, a))
        self._body = self._body or tag == 'body'
        for key in ('alt', 'aria-label', 'title', 'placeholder'):
            if a.get(key):
                self.said.append(a[key])
        if tag == 'meta' and a.get('name', '').lower() == 'description':
            self.said.append(a.get('content', ''))
        self.said.extend(v for k, v in a.items() if _NUMBER_DATA.match(k) and v)
        self.scripts.extend(v for k, v in a.items() if k.startswith('on'))
        if a.get('style'):
            self.styles.append(a['style'])
        if tag == 'form':
            self._form = {'attrs': a, 'names': []}
            self.forms.append(self._form)
        if tag in ('input', 'select', 'textarea', 'button') and a.get('name') and self._form is not None:
            self._form['names'].append(a['name'])
        if tag in ('script', 'style', 'noscript', 'template', 'title'):
            self._inside.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self._inside and self._inside[-1] == tag:
            self._inside.pop()

    def handle_endtag(self, tag):
        if self._inside and self._inside[-1] == tag:
            self._inside.pop()
        if tag == 'form':
            self._form = None

    def handle_data(self, data):
        inside = self._inside[-1] if self._inside else None
        if inside == 'script':
            self.scripts.append(data)
        elif inside == 'style':
            self.styles.append(data)
            self.said.extend(re.findall(r'content\s*:\s*["\']([^"\']*)["\']', data))
        elif inside == 'title' or not self._body:
            self.said.append(data)
        elif inside is None and data.strip():
            self.visible.append(data)


def parse(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    page.close()
    return page


def _invented(texts, canon: dict) -> list[str]:
    numbers, vague = set(canon['numbers']) | {canon['year']}, set(canon['vague'])
    out: list[str] = []
    for text in texts:
        if _ENUMERATOR.match(text):
            continue
        for m in N.mentions(text):
            if (m.value is None and m.text not in vague) or (m.value is not None and m.value not in numbers):
                out.append(f'the page states {m.text!r}, a number the customer never wrote')
        for kind, pattern in (('money', _MONEY), ('percent', _PERCENT)):
            for found in pattern.findall(text):
                value = N.norm_number(found if isinstance(found, str) else found[0] or found[1])
                if value not in canon[kind]:
                    out.append(f'the page states {value} as {kind}, which the customer never wrote')
    return out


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
    out: list[str] = []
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
    out += _invented(page.visible + page.said, canon)
    everything = '\n'.join([html, *(scripts or {}).values()])
    for mail in sorted({m.lower() for m in _EMAIL.findall(everything)}):
        if mail not in canon['emails'] and not _IMAGE_NAME.search(mail):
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
    for tag, a in page.tags:
        if tag in ('iframe', 'frame', 'object', 'embed', 'base'):
            out.append(f'the page has a <{tag}> element')
        if tag == 'meta' and a.get('http-equiv', '').lower() == 'refresh':
            out.append('the page redirects itself (meta refresh)')
        if a.get('formaction') or a.get('form'):
            out.append(f'a <{tag}> overrides where a form is sent (formaction or form attribute)')
        for key in ('href', 'src', 'action', 'formaction', 'xlink:href'):
            url = a.get(key, '')
            if re.sub(r'[\x00-\x20]', '', url).lower().startswith('javascript:'):
                out.append(f'a javascript: URL in <{tag} {key}>')
            if _host(url) == 'wa.me' and urlparse(url).path != urlparse(canon['wa'] or '').path:
                out.append(f'a WhatsApp link to a number the customer did not give: {url[:80]}')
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
    for code in [*page.scripts, *(scripts or {}).values()]:
        found = _NETWORK.search(code)
        if found:
            out.append(f'a script uses {found.group(0).strip()!r}: the page sends and evaluates nothing')
    return list(dict.fromkeys(out))


def check(repository: dict, canon: dict) -> list[str]:
    from .render import PAGE
    html = repository.get(PAGE)
    if not isinstance(html, str) or not html.strip():
        return [f'{PAGE} is missing: the whole site is that one page']
    scripts = {p: t for p, t in repository.items() if p.startswith('public/') and p.endswith('.js') and isinstance(t, str)}
    out = page_findings(html, canon, scripts)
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
        out[R.PAGE] = html
    ids = [a.id for a in state.spec.acceptance]
    manifest = json.loads(R.project_json(sheet, ids, contract))
    manifest['site_route'] = MANIFEST_ROUTE
    token = f"--color-primary: {contract['tokens']['--color-primary']}"
    # the library's plan expects each fact as the library's own markup writes it ('250\xa0₪'); a page written freely is held
    # to the facts by the fixed tests on its visible text (render.TEST_SITE), so the plan asks for the colour token only
    for step in manifest['web_saas_acceptance']['personas'][0]['steps']:
        if step['id'] == 'S1':
            step['expect_text_contains'] = [token]
    out.update({'app.py': R.APP_PY, 'tests/test_site.py': R.TEST_SITE,
                R.FACTS_JSON: R.facts_json(sheet, ids, contract, state.order_names),
                '.omni/project.json': json.dumps(manifest, ensure_ascii=False, indent=1) + '\n',
                CANON_JSON: json.dumps(state.canon, ensure_ascii=False, indent=1, sort_keys=True) + '\n',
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
    """Around the whole chain: the page's own rules, every round, whatever the chain said (they read the repository only)."""

    def __init__(self, inner, canon: dict, record: dict, frozen: dict | None = None):
        self._inner, self.canon, self.record, self.frozen = inner, canon, record, frozen or {}

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        findings = [f'{p} is written by the platform and was changed' for p, text in sorted(self.frozen.items())
                    if repository.get(p) != text]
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
    canon = canon_of(customer_words(sheet, prompt), wa=wa_url(sheet), year=route.year,
                     domain=domain['slug'] if domain else None)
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


def guard_modification(executor, *, repository: dict, followup: str, account_id):
    """The same executor for every build but a full page of the owner's; there the gate judges the changed page against
    what the build stored, widened by the change request's own words, and the platform's files may not change."""
    from .. import pricing
    from .render import APP_PY, FACTS_JSON, SiteRenderDefect
    if not is_full_page(repository) or not pricing.owner_account(account_id):
        return executor
    try:
        stored = json.loads(repository[CANON_JSON])
    except (KeyError, ValueError) as exc:
        raise SiteRenderDefect(f'{CANON_JSON} is missing or unreadable: the page cannot be judged') from exc
    canon = canon_of(followup or '', wa=stored.get('wa'), year=stored.get('year'), domain=stored.get('domain'), extra=stored)
    frozen = {p: repository[p] for p in ('app.py', 'tests/test_site.py', '.omni/project.json', FACTS_JSON, CANON_JSON)
              if p in repository}
    if repository.get('app.py') != APP_PY:
        _LOG.warning('SITE_FULL_PAGE_SERVER_DIFFERS the stored server is an earlier version of the platform\'s')
    _enforce_visual(executor)
    return FullPageGate(executor, canon, {'schema': MANIFEST_ROUTE, 'rounds': 0}, frozen)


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
