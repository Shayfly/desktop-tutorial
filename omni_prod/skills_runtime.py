"""Skills that actually run in the web build path (Agent OS spec §10, 2026-10-08).

`skills_registry.py` lists 104 capability skills, none of which shaped what the
agents wrote. The founder's first real product (task list, 2026-10-08)
showed what was missing: a due date in year 2356 accepted, errors in alert(),
an active filter that silently hid new rows, apostrophes shown as "&#x27;",
a "done" button on finished tasks, and login requirements added although the
request said "without login".

Each skill here follows the shared contract: purpose and boundaries, which
agent roles use it, guidance injected into those agents' prompts, a
checklist the QA Verifier reviews against, and deterministic static checks
over the generated repository. Skills have no side effects of their own (no
provider calls, no writes); the QA Verifier that uses them does, under the
build's budget. A build records which skills (key@version) were applied.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Callable

from . import skill_checks as _checks
from .offscreen import VISUALLY_HIDDEN

ROLE_ARCHITECT = 'architect'
ROLE_GENERATOR = 'generator'
ROLE_REPAIR = 'repair'
ROLE_EVOLUTION = 'evolution'
ROLE_REVIEWER = 'reviewer'
# The website crew's stations (site_content/): their skills load by task kind (Skill.kinds), never on every call.
ROLE_PAGE_DEVELOPER = 'page_developer'
ROLE_PAGE_REVIEWER = 'page_reviewer'


def reads_source(reason: str):
    """Michael 2026-11-10 condition 4: a static check that reads SOURCE files (not the served page) must say why.
    tests/test_gate_mutations_20261110.py fails on any check that calls _text_files without this declaration."""
    def mark(fn):
        fn.reads_source = reason
        return fn
    return mark


def _anchor(text: str) -> str:
    """Short hash of the DOM node a finding points at; identical anchors across rounds mean the product did not change there."""
    import hashlib
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()[:12]


@dataclass(frozen=True)
class StaticFinding:
    skill: str
    severity: str  # 'blocking' | 'advisory'
    file: str
    problem: str
    fix: str
    anchor: str | None = None      # hash of the DOM node judged (markup gates); None for code checks
    probe: str | None = None       # the check that produced it (omni_prod.probe_manifest key)

    def to_dict(self) -> dict:
        return {'skill': self.skill, 'severity': self.severity, 'file': self.file,
                'problem': self.problem, 'fix': self.fix, 'source': 'static', 'anchor': self.anchor,
                'probe': self.probe}


@dataclass(frozen=True)
class Skill:
    key: str
    version: str
    purpose: str
    boundaries: str
    roles: tuple[str, ...]
    guidance: str
    checklist: tuple[str, ...]
    static_checks: tuple[Callable[[dict, dict], list[StaticFinding]], ...] = ()
    # The same kind of check, run only when the review's context says so (OMNI_SKILL_CHECKS, the owner's account; omni_prod/skill_checks).
    owner_checks: tuple[Callable[[dict, dict], list[StaticFinding]], ...] = ()
    # Task kinds this skill's guidance loads for (a crew station's group: 'opening', 'offer', 'proof', 'contact'; the
    # reviewer's 'review'). () = every call of its roles, the behaviour of every skill that existed before kinds did.
    kinds: tuple[str, ...] = ()
    # Measures the DELIVERED stylesheet, not the prompt: measure(css, hebrew) -> {'status': MET | NOT_MET | NOT_MEASURABLE,
    # 'detail': str}. The result goes to the reviewer as a fact and into the build evidence; it forces nothing until it is
    # calibrated on real stylesheets (the orchestrator's decision of 2026-12-20, after the review of #821).
    measure: Callable[[str, bool], dict] | None = None
    # Contract fields (§10) that are the same for every skill in this pack.
    side_effects: str = 'none (pure guidance and repository inspection)'
    budget: str = 'no direct spend; reviewer calls are charged to the build budget'
    failure_modes: tuple[str, ...] = field(default_factory=lambda: (
        'blocking finding -> repairable REVIEW failure', 'advisory finding -> recorded in evidence only'))

    def ref(self) -> dict:
        return {'key': self.key, 'version': self.version}


LEGAL_PAGE_PATH = 'public/legal.html'        # the content route's legal page (site_content/legal.py LEGAL_PAGE)


def _engine_legal_page(repository: dict, context: dict) -> bool:
    """True only for the legal page this engine wrote in THIS build (warehouse 127). The content route records the sha256 of
    each legal page it writes (core.site_legal_written, set only when the route decision was the library route) and the
    review hands that record in as context['engine_written']; the page counts only if the repository's file is that exact
    text. Nothing is read from the repository to decide it: a legacy build, a build with the flag off, or a page a model
    wrote or edited has no record or another hash, and is judged like any page."""
    written = context.get('engine_written')
    page = repository.get(LEGAL_PAGE_PATH)
    if not isinstance(written, dict) or not isinstance(page, str):
        return False
    import hashlib
    sha = written.get(LEGAL_PAGE_PATH)
    return isinstance(sha, str) and hashlib.sha256(page.encode('utf-8')).hexdigest() == sha


def _text_files(repository: dict) -> dict[str, str]:
    return {p: c for p, c in repository.items() if isinstance(c, str)
            and p.lower().endswith(('.py', '.html', '.js', '.mjs', '.css', '.htm'))
            and not p.startswith(('tests/', 'test_')) and '/test_' not in p}


def _hebrew(context: dict) -> bool:
    return bool(re.search(r'[֐-׿]', context.get('request', '') or ''))


def _pages(repository: dict, context: dict) -> dict[str, str]:
    """The pages a gate judges (Michael 2026-11-10: "no gate reads source code; all run against the served page").

    When the preview smoke captured what GET / serves (context['rendered_pages']), that is the only page judged: a
    page built inside a Python string or a template is seen as the user sees it (bld_1721136c: dir="rtl" was in the
    rendered page, the gate read page.py and burned two repair rounds). Without a rendered page -- unit tests, the
    quality gate before any sandbox run -- only real .html/.htm files count; HTML inside .py/.js is never judged,
    because a string in code is not the page. The content route's own legal page (warehouse 127; _engine_legal_page: this
    build's own route wrote exactly this text) is left out here as it is when a page was captured, because the facts a customer gave belong to the
    home page; a page at that path that the engine did not write is judged like any other."""
    rendered = context.get('rendered_pages')
    if isinstance(rendered, dict) and isinstance(rendered.get('/'), str) and rendered['/'].strip():
        return {'(served page /)': rendered['/']}
    skip = LEGAL_PAGE_PATH if _engine_legal_page(repository, context) else None
    return {p: c for p, c in _text_files(repository).items()
            if p.lower().endswith(('.html', '.htm')) and p != skip}


def _page_css(repository: dict, context: dict, pages: dict) -> str:
    css = ' '.join(re.findall(r'<style[^>]*>(.*?)</style>', ' '.join(pages.values()), re.S | re.I))
    rendered = context.get('rendered_pages')
    if isinstance(rendered, dict) and isinstance(rendered.get('assets'), str):
        return css + ' ' + rendered['assets']
    return css + ' ' + ' '.join(c for p, c in _text_files(repository).items() if p.lower().endswith('.css'))


# ---------------------------------------------------------------- static checks

@reads_source('alert()/confirm()/prompt() are JavaScript calls: they exist only in code, never in the served DOM')
def _no_browser_dialogs(repository: dict, context: dict) -> list[StaticFinding]:
    out = []
    for path, text in _text_files(repository).items():
        if re.search(r'(?<![\w.])(alert|confirm|prompt)\s*\(', text) or re.search(r'window\.(alert|confirm|prompt)\s*\(', text):
            out.append(StaticFinding('skill.form_validation', 'blocking', path,
                                     'uses a browser dialog (alert/confirm/prompt) to talk to the user',
                                     'show the message inside the page next to the field or in a status area'))
    return out


_CONVERSION = re.compile(r'(?<![\w.])(int|float)\(')
_INPUT_HINTS = ('json', 'payload', 'body', 'request.get_json', '["', "['")


def _call_argument(line: str, open_paren: int) -> str:
    """The text between the conversion's parenthesis and its matching close (same line)."""
    depth = 0
    for i in range(open_paren, len(line)):
        if line[i] == '(':
            depth += 1
        elif line[i] == ')':
            depth -= 1
            if depth == 0:
                return line[open_paren + 1:i]
    return line[open_paren + 1:]


@reads_source('int() of request input is server code; the served page cannot show it')
def _unguarded_int_conversion(repository: dict, context: dict) -> list[StaticFinding]:
    """Run 39313029465 (2026-10-19): POST /api/matches did int(score), so 2.9 and true were accepted as other scores.
    An int()/float() of request input with no try in the 15 lines up to it and no isinstance( before it in them."""
    out = []
    for path, text in _text_files(repository).items():
        if not path.endswith('.py'):
            continue
        lines = text.splitlines()
        for n, line in enumerate(lines):
            for m in _CONVERSION.finditer(line):
                arg = _call_argument(line, m.end() - 1)
                if not any(h in arg for h in _INPUT_HINTS):
                    continue
                # 2026-11-10 (gate regression fixture): int(os.environ["PORT"]) is configuration, not request input;
                # every product reads its port this way (preview contract).
                if re.search(r'os\.(?:environ|getenv)\b', arg):
                    continue
                window = lines[max(0, n - 14):n] + [line[:m.start()]]
                if any(re.search(r'^\s*try\s*:', w) for w in window) or any('isinstance(' in w for w in window):
                    continue
                out.append(StaticFinding('skill.data_integrity', 'blocking', f'{path}:{n + 1}',
                                         f'{m.group(1)}() of request input without a type check: {line.strip()[:120]}',
                                         'validate type before converting; return 400 on a bad value'))
    return out


@reads_source('html.escape() before an INSERT is server code: double-escaping is visible only at the source')
def _escape_once(repository: dict, context: dict) -> list[StaticFinding]:
    out = []
    for path, text in _text_files(repository).items():
        if path.endswith('.py') and re.search(r'html\.escape\(', text) and re.search(r'INSERT\s+INTO', text, re.I):
            out.append(StaticFinding('skill.text_locale', 'blocking', path,
                                     'escapes text before storing it (html.escape near INSERT), so quotes show as &#x27;',
                                     'store the raw text; escape only when rendering (textContent in the page)'))
    return out


def _rtl_for_hebrew(repository: dict, context: dict) -> list[StaticFinding]:
    if not _hebrew(context):
        return []
    pages = _pages(repository, context)
    # A page that sets dir itself (an English version with dir="ltr") made its choice; one with no dir at all did not.
    missing = [p for p, c in pages.items() if '<html' in c.lower() and not re.search(r'dir\s*=\s*["\']rtl', c, re.I)
               and not re.search(r'<html\b[^>]*\bdir\s*=', c, re.I)]
    if missing:
        tag = re.search(r'<html\b[^>]*>', pages[missing[0]], re.I)
        return [StaticFinding('skill.text_locale', 'blocking', missing[0],
                              'Hebrew product without dir="rtl" on the page',
                              'set <html lang="he" dir="rtl">', anchor=_anchor(tag.group(0) if tag else ''))]
    return []


def _time_ranges_isolated(repository: dict, context: dict) -> list[StaticFinding]:
    """Michael 2026-11-15: a time range on a right-to-left page is isolated with <bdi dir="ltr">, or the browser shows
    "07:00–19:00" as "19:00–07:00" (the butcher page, bld_83529c13). Judged on the served page (bidi_ranges)."""
    from .bidi_ranges import unwrapped_ranges
    out = []
    for path, page in _pages(repository, context).items():
        tag = re.search(r'<html\b[^>]*>', page, re.I)
        if not tag or not re.search(r'\bdir\s*=\s*["\']?rtl', tag.group(0), re.I):
            continue
        found = unwrapped_ranges(page)
        if found:
            ranges = ', '.join(t for _, t in found[:4])
            out.append(StaticFinding('skill.text_locale', 'blocking', path,
                                     f'time range(s) {ranges} on a right-to-left page are shown reversed '
                                     f'(e.g. "{found[0][1]}" reads as its end hour first)',
                                     'wrap each time range in <bdi dir="ltr">…</bdi>', anchor=_anchor(found[0][1])))
    return out


_CSS_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_CSS_URL = re.compile(r'url\([^)]*\)', re.I)
_CSS_BLOCK = re.compile(r'\{([^{}]*)\}')                 # innermost blocks: rules, also inside @media
_CSS_DECL = re.compile(r'^\s*-{0,2}[A-Za-z][\w-]*\s*:\s*\S')


def css_declaration_count(css: str) -> int:
    """Declarations in rule blocks, the last one of a block included whether or not it ends with ';'.

    Paid run 39377332673 (2026-10-20): the old count matched only `prop: value;`, so in minified CSS
    (`a{color:red}`) the last declaration of every block was dropped -- 10 of 13 on the build's own CSS -- and
    the page was reported as "only 22-35 CSS declarations". url(...) contents (data: URIs carry ';') and comments
    are removed first; a selector like `a:hover` is outside the braces and never counted."""
    css = _CSS_URL.sub('url()', _CSS_COMMENT.sub('', css))
    return sum(1 for block in _CSS_BLOCK.findall(css) for part in block.split(';') if _CSS_DECL.match(part))


def _styled_page(repository: dict, context: dict) -> list[StaticFinding]:
    """Founder 2026-10-09: "no colour, not a real site that looks good". The
    page must carry a real design system, not the browser's default look."""
    pages = {p: c for p, c in _pages(repository, context).items() if '<html' in c.lower()}
    if not pages:
        return []
    css = _page_css(repository, context, pages)
    declarations = css_declaration_count(css)
    problems = []
    if declarations < 40:
        problems.append(f'only {declarations} CSS declarations: the page shows the browser default look')
    if '--' not in css:
        problems.append('no colour/spacing tokens (CSS custom properties)')
    if '@media' not in css:
        problems.append('no responsive rule (@media) for phones')
    if not problems:
        return []
    return [StaticFinding('skill.visual_design', 'blocking', '(html page)', '; '.join(problems),
                          'add the design system described in skill.visual_design: tokens on :root, header, cards, '
                          'styled form controls and buttons, table styling, status badges, and a phone layout')]


@reads_source('innerHTML with interpolation is a script-level XSS pattern; the DOM shows the symptom only when attacked')
def _innerhtml_interpolation(repository: dict, context: dict) -> list[StaticFinding]:
    out = []
    for path, text in _text_files(repository).items():
        if re.search(r'\.innerHTML\s*[+]?=\s*`[^`]*\$\{', text):
            out.append(StaticFinding('skill.text_locale', 'advisory', path,
                                     'builds HTML from data with innerHTML and ${...}',
                                     'create elements and set textContent for user data'))
    return out


@reads_source('SQL built with f-strings/format is server code with no trace on the page')
def _sql_string_formatting(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.security_basics: execute() with an f-string, % or .format() builds SQL from values."""
    out = []
    pat = re.compile(r'\.execute(?:many)?\(\s*(?:f["\']|["\'][^"\']*["\']\s*(?:%|\.format\())')
    for path, text in _text_files(repository).items():
        if path.endswith('.py'):
            for n, line in enumerate(text.splitlines(), 1):
                if pat.search(line):
                    out.append(StaticFinding('skill.security_basics', 'advisory', f'{path}:{n}',
                                             'SQL built with string formatting: ' + line.strip()[:120],
                                             'pass values as parameters: execute("... WHERE id = ?", (item_id,))'))
    return out


# 2026-11-10 (mutation fixture): "[שם העסק]" / "[כתובת]" bracket placeholders in Hebrew were not caught.
_PLACEHOLDER = re.compile(r'lorem ipsum|dolor sit amet|\bItem [0-9]\b|Your Company|Company Name|'
                          r'\[(?:שם|כתובת|טלפון|מייל|תיאור|לוגו|שעות|מחיר)[^\]]{0,30}\]|'
                          r'\[(?:name|address|phone|email|description|logo|hours|price)[^\]]{0,30}\]|TODO:|TBD\b', re.I)


def _placeholder_copy(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.copy_quality: template text left in what the user sees."""
    out = []
    for path, text in _pages(repository, context).items():
        m = _PLACEHOLDER.search(text)
        if m:
            out.append(StaticFinding('skill.copy_quality', 'advisory', path,
                                     f'placeholder text in the product: {m.group(0)!r}',
                                     'write the real text for this business, or a clearly marked owner field'))
    return out


_STREET = re.compile(r"(?:רחוב|רח['\u05F3]|ר[\"\u05F4]ח|שדרות|שד['\u05F3]|דרך|סמטת|כיכר|שارع|ش\.?)\s+(?:[\u0590-\u05FF\u0600-\u06FF\"'\u05F3\u05F4-]+\s+){0,3}?[\d\u0660-\u0669]{1,4}\b")
_TESTIMONIAL_HEAD = re.compile(r'<h[1-4][^>]*>[^<]*(?:המלצות|ביקורות|לקוחות מספרים|מה אומרים|testimonials|reviews|what (?:our )?customers say)[^<]*</h[1-4]>', re.I)
_TESTIMONIAL_LABEL = re.compile(r'לדוגמה|להמחשה|דוגמה בלבד|sample|illustrative|example', re.I)


def _canon(context: dict):
    from .fact_canon import Canon, build_canon
    given = context.get('canon')
    if isinstance(given, Canon):
        return given
    if isinstance(given, dict):
        return Canon.from_dict(given)
    return build_canon(context.get('request', '') or '')


def _visible_and_links(text: str) -> str:
    """Page text plus tel:/wa.me targets; scripts and styles dropped, other attributes ignored."""
    text = re.sub(r'<(script|style)\b.*?</\1>', ' ', text, flags=re.S | re.I)
    links = ' '.join(re.findall(r'(?:tel:|wa\.me/|api\.whatsapp\.com/send\?phone=)([+\d\s\-.]{7,})', text, re.I))
    from .fact_canon import decode_entities
    return decode_entities(re.sub(r'<[^>]+>', ' ', text)) + ' ' + links


def _testimonial_items(section: str) -> list[tuple[str, str]]:
    """(normalised quote, normalised author) for each testimonial in a section: one per <blockquote>/<figure>/<q>/<li>,
    else one per quoted span followed by a dash and a name."""
    from .fact_canon import decode_entities, norm_quote
    # 2026-11-10 regression on the approved cafe: its quotes are written as &ldquo;...&rdquo; -- judge the text a
    # visitor reads; every entity is decoded (the canon side does the same).
    section = decode_entities(section)
    blocks = re.findall(r'<(blockquote|figure|li)\b[^>]*>(.*?)</\1>', section, re.S | re.I)
    texts = [re.sub(r'<[^>]+>', ' ', b) for _, b in blocks] or \
        [m.group(0) for m in re.finditer(r'[“"„\u05F4][^”"\u05F4<]{8,}[”"\u05F4][^“"„<]{0,40}', re.sub(r'<[^>]+>', ' ', section))]
    out = []
    for t in texts:
        t = re.sub(r'\s+', ' ', t).strip()
        if len(t) < 8:
            continue
        m = re.search(r'[“"„\u05F4]([^”"\u05F4]{4,})[”"\u05F4]\s*[–—-]?\s*(.*)$', t)
        if m:
            quote, author = m.group(1), m.group(2)
        else:
            parts = re.split(r'\s[–—-]\s', t)
            quote, author = (' – '.join(parts[:-1]), parts[-1]) if len(parts) > 1 else (t, '')
        # a city may follow the author after a comma ("דנה, חיפה"): drop it before normalising
        out.append((norm_quote(quote), norm_quote(author.split(',')[0])))
    return out


def _review_matches(quote: str, author: str, given: str) -> bool:
    """Quote identical after normalisation; author compatible (Michael 2026-11-10): the page author, before a comma
    (a city may follow), is a prefix or a token subset of the canon author or the other way round. "דנה כ'" and
    "דנה, חיפה" match "דנה"; "דוד" never matches "דנה"."""
    g_quote, _, g_author = given.partition('|')
    if quote != g_quote:
        return False
    page = (author or '').strip()
    pt, gt = page.split(), g_author.split()
    if not pt or not gt:
        return True            # omitting the author, or a request that gave none, invents nothing
    return (set(pt) <= set(gt) or set(gt) <= set(pt) or g_author.startswith(page) or page.startswith(g_author))


def _aggregate_claims(page_text: str, canon) -> list[str]:
    """Michael 2026-11-10: "מעל 50 ביקורות" is not a quote. A count/rating claim needs that number in the canon."""
    from .fact_canon import count_facts
    return sorted({ref.strip() for kind, value, ref in count_facts(page_text) if value not in canon.values(kind)})


def _street_core(page_span: str, canon_addr: str) -> bool:
    """The page may drop the city: "רח' הנביאים 12" matches canon "רחוב הנביאים 12 חיפה"."""
    from .fact_canon import addr_key
    page_tokens, want = addr_key(page_span).split(), addr_key(canon_addr).split()
    return bool(page_tokens) and all(t in want for t in page_tokens) and any(t.isdigit() for t in page_tokens)


def _invented_contact(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.copy_quality truth gate (CEO 2026-11-09, Michael 2026-11-10): the served page is compared with the fact
    canon of the approved request, not with a guess. A phone/WhatsApp number (E.164) or a street address (normalised)
    on the page that is not in the canon is invented. Testimonials need a canon source or an "לדוגמה" label."""
    from .fact_canon import (addr_matches, bare_sample_handles, page_dummy_phones, page_links_network, page_phones,
                             handle_answers, own_request_handles, page_shows_handle, page_shows_any_handle, sample_handles, unconfirmed_networks)
    canon = _canon(context)
    phones, streets = canon.values('phone'), canon.values('address')
    out = []
    for path, text in _pages(repository, context).items():
        page = _visible_and_links(text)
        shown, odd = page_phones(page)
        # a template's sample number (054-0000000) is skipped by page_phones as DUMMY; shown on a page it is invented
        bad_phones = sorted(shown - phones) + page_dummy_phones(page)
        bad_streets = sorted({m.group(0).strip() for m in _STREET.finditer(page)
                              if not any(addr_matches(m.group(0), s) or _street_core(m.group(0), s) for s in streets)})
        if odd:
            out.append(StaticFinding('skill.copy_quality', 'advisory', path,
                                     f'number(s) that look like a phone but do not parse: {", ".join(odd[:3])}',
                                     'write phone numbers with their prefix (050-123-4567 or +972-50-123-4567)'))
        claims = [c for c in _aggregate_claims(page, canon)
                  if not _TESTIMONIAL_LABEL.search(text)]
        if claims:
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     f'review/rating counts not in the approved request: {", ".join(claims[:3])}',
                                     'remove the count, use the one the request gives, or mark the section "(לדוגמה)"',
                                     anchor=_anchor(' '.join(claims))))
        # #335 (Michael 2026-11-13): opening hours on the page are compared with the customer's, day by day. Hours the
        # customer did not give are invented; hours that differ from theirs (or open on a day they said is closed)
        # contradict an explicit request -- the more serious of the two. Both block.
        from .opening_hours import compare, decode, parse
        invented, contradicted = compare(parse(page), decode(canon.values('hours_day')))
        if contradicted:
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     'opening hours contradict what the customer wrote: ' + '; '.join(contradicted),
                                     'show exactly the hours the customer gave (a day they said is closed stays closed)',
                                     anchor=_anchor(' '.join(contradicted))))
        if invented:
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     'opening hours the customer never gave (invented): ' + ', '.join(invented),
                                     'show only hours the customer gave; with none, leave the hours out or ask for them',
                                     anchor=_anchor(' '.join(invented))))
        # Michael 2026-11-14: a fact the customer GAVE and the page leaves out blocks too -- not only an invented one.
        # Required: every phone, street address and day of opening hours in the canon (a day they said is closed
        # included). Read from the visible page (tel:/wa.me targets count for a phone; JSON-LD or a <meta> does not).
        missing = [f'phone {p}' for p in sorted(phones - shown)]
        page_streets = [m.group(0) for m in _STREET.finditer(page)]
        missing += [f'address {s}' for s in sorted(streets)
                    if not any(addr_matches(ps, s) or _street_core(ps, s) for ps in page_streets)]
        from .opening_hours import _NAMES, _show
        given_days, page_days = decode(canon.values('hours_day')), parse(page)
        missing += [f'hours {_NAMES[day]} {_show(given_days[day])}' for day in sorted(given_days) if day not in page_days]
        if missing:
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     'facts the customer gave are missing from the page: ' + '; '.join(missing[:6]),
                                     'show every phone, address and opening-hours day the customer gave, exactly as '
                                     f'given (canon {canon.hash}); a fact is left out only when the customer waived it',
                                     anchor=_anchor(' '.join(missing[:3]))))
        if bad_phones or bad_streets:
            what = ', '.join(bad_phones[:3] + bad_streets[:3])
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     f'contact details not in the approved request (invented): {what}',
                                     'show only the phone/WhatsApp number and address the request gives '
                                     f'(canon {canon.hash}); leave a contact line or button out when it has no real value',
                                     anchor=_anchor(what)))
        # review 2 of #647 (S-4): a handle the customer left as a template slot ("[@kala.jaffa]") is the template's sample,
        # not their account; a page that shows or links it points visitors at a stranger's profile
        request = context.get('request', '') or ''
        bare = {h.lower() for h in bare_sample_handles(request)}
        samples = ['@' + h for h in sample_handles(request) if page_shows_handle(text, h, bare=h.lower() in bare)]
        unconfirmed = unconfirmed_networks(request)
        mine = own_request_handles(request)         # B-1 of round 7: (network, handle) the customer wrote in their own request
        samples += ['a link to ' + n + ' (the customer did not confirm a handle)' for n in unconfirmed
                    if page_links_network(text, n, allowed=[h for net, h in mine if net == n])]
        if unconfirmed:     # round 6 of #647 (S-3): no @handle text either, except one the customer confirmed
            given = [v[1] for v in handle_answers(request).values() if v[1]] + [h for _, h in mine]
            samples += ['@' + h for h in page_shows_any_handle(text, given) if '@' + h not in samples]
        if samples:
            out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                     'a social handle the customer left as a template sample is shown or linked: '
                                     + ', '.join(samples[:3]),
                                     'show no link or handle for a value the customer gave only in square brackets; '
                                     'leave the social link out until they send their own',
                                     anchor=_anchor(' '.join(samples))))
        head = _TESTIMONIAL_HEAD.search(text)
        if head:
            # 2026-11-10 gate regression: the cafe's request GAVE its three reviews ("..." – דנה); they are canon facts.
            # A section passes when it is labelled as sample, or every quote on it is one the request gave.
            section = text[head.end():head.end() + 4000]
            nxt = re.search(r'<h[1-4]\b', section, re.I)          # the section ends at the next heading (a menu <li>
            section = section[:nxt.start()] if nxt else section    # list after it is not a testimonial)
            items = _testimonial_items(section)
            given = canon.values('review')
            # Michael 2026-11-10: LITERAL. An item is sourced only when its quote is identical to a given review after
            # normalisation (punctuation, spaces, niqqud) AND its author is that review's author. A paraphrase blocks.
            unknown = [f'{q[:50]} – {a[:20]}' for q, a in items if not any(_review_matches(q, a, g) for g in given)]
            sourced = bool(items) and not unknown
            if len(items) >= 2 and not sourced and not _TESTIMONIAL_LABEL.search(section) \
                    and not _TESTIMONIAL_LABEL.search(head.group(0)):
                out.append(StaticFinding('skill.copy_quality', 'blocking', path,
                                         'testimonials with no source in the approved request and no "לדוגמה" label'
                                         + (f': {"; ".join(unknown[:3])}' if unknown else ''),
                                         'label the section "(לדוגמה)" / "sample reviews", or remove it until the owner '
                                         'provides real reviews', anchor=_anchor(head.group(0) + section[:600])))
    return out


def _images_without_alt(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.accessibility: a content <img> with no alt (mutation fixture 2026-11-10 found no gate for it)."""
    out = []
    for path, text in _pages(repository, context).items():
        imgs = re.findall(r'<img\b[^>]*>', text, re.I)
        missing = [i for i in imgs if not re.search(r'\balt\s*=', i, re.I) and 'aria-hidden' not in i and 'role="presentation"' not in i]
        if missing:
            out.append(StaticFinding('skill.accessibility', 'advisory', path,
                                     f'{len(missing)} image(s) without alt text',
                                     'give every content image an alt that says what it shows; alt="" only for decoration',
                                     anchor=_anchor(''.join(missing))))
    return out


def _unlabelled_inputs(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.accessibility: an <input>/<select>/<textarea> with an id that no <label for> names."""
    out = []
    for path, text in _pages(repository, context).items():
        ids = re.findall(r'<(?:input|select|textarea)\b(?![^>]*type=["\'](?:hidden|submit|button)["\'])[^>]*\bid=["\']([^"\']+)', text, re.I)
        labelled = set(re.findall(r'<label\b[^>]*\bfor=["\']([^"\']+)', text, re.I))
        missing = [i for i in ids if i not in labelled and f'aria-label' not in text.split(f'id="{i}"')[0][-200:]]
        if missing:
            out.append(StaticFinding('skill.accessibility', 'advisory', path,
                                     f'form fields without a <label for>: {", ".join(missing[:5])}',
                                     'give every field a visible <label for="id">'))
    return out


# ---------------------------------------------------------------- the skill pack

REQUEST_FIDELITY = Skill(
    key='skill.request_fidelity', version='2',
    purpose='What the user stated explicitly decides scope; defaults never override it.',
    boundaries='Scope and requirements only; does not choose libraries or layout.',
    roles=(ROLE_ARCHITECT, ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Preserve confirmed requirements, exclusions and acceptance ids across handoffs and repairs. '
        'Reference examples can guide presentation only; business facts, prices and testimonials need approved sources. '
        'Request fidelity: an explicit statement in the request overrides every platform default. If the request says '
        'there is no login / no users ("בלי התחברות"), do not add sign-up, login, sessions, roles or permissions anywhere '
        '(requirements, acceptance, code, tests, web_saas_acceptance kinds). Do not add features the user did not ask for, '
        'except the quality basics below. Keep the request language for every user-facing text.'),
    checklist=('Nothing the user explicitly excluded exists in the product (e.g. login when "without login").',
               'Every feature the user listed is reachable from the main page.'),
    owner_checks=_checks.REQUEST_FIDELITY,
)

REQUEST_FIDELITY_GUIDANCE = (
    f' Product quality skill ({REQUEST_FIDELITY.key}@{REQUEST_FIDELITY.version}): {REQUEST_FIDELITY.guidance}'
)

FORM_VALIDATION = Skill(
    key='skill.form_validation', version='1',
    purpose='Every input is checked on the server and the user sees a clear message next to the problem.',
    boundaries='Forms and API input; not business rules unique to the product.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Forms: validate every field on the server and answer HTTP 400 with JSON {"error": "<message in the request '
        'language>", "field": "<name>"}; also validate in the page before sending. Required fields cannot be empty or only '
        'spaces; limit text length (e.g. 200). Dates must be real calendar dates in a sensible window: a deadline or '
        'appointment is not in the past and not more than 5 years ahead unless the request says otherwise; reject years '
        'like 0002 or 2356. Show the error inside the page next to the field or in a status line, never with alert(), '
        'confirm() or prompt(), and keep what the user typed. Add a test for at least one invalid input per form.'),
    checklist=('Invalid input (empty, too long, impossible date) is refused by the server with 400 and a readable message.',
               'Errors appear inside the page, never in a browser dialog.',
               'The form keeps the typed values after an error.'),
    static_checks=(_no_browser_dialogs,),
)

UI_STATES = Skill(
    key='skill.ui_states', version='1',
    purpose='The page never leaves the user guessing: empty, loading, error, filtered and done states are visible.',
    boundaries='Presentation of state; not visual branding.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'UI states: show an empty-state sentence when a list has no rows; show a short status after every action '
        '(added, deleted, error). When a filter or search is active, show it above the list ("מוצג סינון לפי: X") with a '
        'clear button, and after adding an item make sure the user sees it (clear the filter or say it is hidden by the '
        'filter). Offer only actions that make sense for the row state (no "mark done" on a done item; offer "undo" or '
        'nothing). Prevent double submission (disable the button while a request is running). A status/banner element '
        'that is hidden after a timeout must be made visible again on every later message (set hidden=false or '
        'style.display="" each time and clear the previous timer) - a message that shows once and never again is a bug.'),
    checklist=('An empty list shows an explanatory sentence.',
               'Every action shows its status message, also the second and third time (no banner left hidden).',
               'An active filter is visible and can be cleared; a newly added item is not silently hidden.',
               'Row actions match the row state; buttons are disabled while a request runs.'),
    owner_checks=_checks.UI_STATES,
)

TEXT_LOCALE = Skill(
    key='skill.text_locale', version='1',
    purpose='Text is stored once, escaped once, and shown in the user\'s language and formats.',
    boundaries='Encoding, direction, dates/numbers formatting.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Text and locale: store user text exactly as typed (parameterised SQL) and escape it only when rendering - set '
        'textContent / create elements, never html.escape before saving and never innerHTML with user data. For a Hebrew '
        'request use <html lang="he" dir="rtl"> and Hebrew labels; store dates as ISO (YYYY-MM-DD) and show them as '
        'DD/MM/YYYY; times as HH:MM 24h; on an RTL page wrap every time range in <bdi dir="ltr"> (07:00-19:00 '
        'otherwise shows reversed) and every Latin handle, email address and URL too: <bdi dir="ltr">@maya.gelato</bdi> '
        '(without it the @ is drawn at the wrong end: "maya.gelato@") -- write it in the page yourself, nothing adds it for you, and a test of that text '
        'compares visible_text(body), not the raw HTML. For another language use that locale\'s conventions (lang attribute, '
        'direction, date order, decimal separator, currency symbol placement); amounts are stored as integers of the '
        'smallest unit (agorot/cents) and formatted only for display.'),
    checklist=('A name with quotes or <b> is shown exactly as typed, not as &#x27; or bold.',
               'Hebrew pages are RTL; dates show as DD/MM/YYYY.'),
    static_checks=(_escape_once, _rtl_for_hebrew, _time_ranges_isolated, _innerhtml_interpolation),
)

DATA_INTEGRITY = Skill(
    key='skill.data_integrity', version='1',
    purpose='The server is the authority on business rules; data stays consistent.',
    boundaries='Server-side rules and storage; not UI.',
    roles=(ROLE_ARCHITECT, ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Data integrity: enforce business rules on the server (e.g. no two bookings in the same slot, no duplicate names '
        'when the request implies uniqueness) and answer 409 with a readable message on a conflict; acting on a missing '
        'id answers 404. Data lives under DATA_DIR. The architect turns each such rule into an acceptance criterion. '
        # T8 (founder 2026-10-21): a resource that can be booked for a time range.
        'ONLY when the product books a resource for a time range (a room, a slot, a class, any resource with capacity) -- skip this for every other product: the overlap rule lives IN THE SERVER, inside '
        'one write transaction, never only in the page. With SQLite (no SELECT ... FOR UPDATE) the equivalent is: '
        'open the connection with isolation_level=None, run BEGIN IMMEDIATE (takes the write lock before reading), '
        'SELECT the resource row, then SELECT any booking of that resource with start < :new_end AND end > :new_start '
        '(on an edit also AND id != :id), and only if none exists INSERT/UPDATE, then COMMIT; on a conflict ROLLBACK '
        'and answer 409 with a readable message. Add a BEFORE INSERT and a BEFORE UPDATE trigger that RAISE(ABORT) on '
        'the same overlap, so the database itself refuses it. Serve with http.server.ThreadingHTTPServer and one '
        'sqlite3 connection per request (timeout=10). Store start and end as UTC ISO-8601 ending in Z; the form gives '
        'local Asia/Jerusalem date and time: convert with zoneinfo.ZoneInfo("Asia/Jerusalem") (daylight time included) '
        'and show every time back in Asia/Jerusalem as DD/MM/YYYY HH:MM. Return start_utc/end_utc (Z) and '
        'start_local/end_local (with the +02:00/+03:00 offset) in the JSON. The architect adds to the acceptance plan: '
        'a step with "concurrent": 2 that POSTs the same booking twice at once and expects exactly one 201 and one 409 '
        '("expect_status": 201, "expect_conflict_status": 409), an edit (PUT/PATCH) that moves a booking onto another '
        'one and expects 409, and a create whose JSON answer has the exact expected start_utc. '
        # Run 39313029465 (2026-10-19): int(score) turned 2.9 into 2 and true into 1.
        'Numeric input contract: every numeric field that comes from the request is converted with a guard: check '
        'the type first (isinstance(v, bool) is NOT a number: true/false are refused; for an integer field accept an int '
        'or a string of digits only, so "2.9" or 2.9 answers 400; for a decimal field "2.9" becomes 2.9), and a value '
        'that cannot be converted answers 400 with a readable message, never 500 and never a different number.'),
    checklist=('Rules implied by the request (uniqueness, no double booking, valid ranges) are enforced by the server.',
               'Missing ids give 404, conflicts 409, with a readable message.',
               'Bookings: two simultaneous requests for one slot -> exactly one accepted (BEGIN IMMEDIATE + trigger); '
               'an edit onto another booking -> 409; times stored UTC (Z), shown Asia/Jerusalem.',
               'Every numeric field from the request is type-checked before int()/float(); a bad value answers 400, '
               'never 500 and never a silently different number.'),
    static_checks=(_unguarded_int_conversion,),
)

VISUAL_DESIGN = Skill(
    key='skill.visual_design', version='1',
    purpose='The product looks like a real, modern site: coherent colours, typography, spacing and components.',
    boundaries='Visual presentation only; never removes or hides functionality, never loads code from other sites.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Visual design. First decide what you build from the request: an APP or DASHBOARD (forms, tables, data screens) '
        'or a BUSINESS or CONTENT SITE (a restaurant, clinic, office, shop, studio, personal brand: pages that present '
        'a business to visitors). Apply the common rules and the guidance of that kind only. '
        'Common rules: ship a complete, polished design system in the page (one <style> block or a CSS file served by '
        'the app), never the browser default look. Define tokens on :root: a primary colour chosen to fit the product '
        'domain (e.g. teal for health, deep blue for finance, warm orange for food, green for sport), a darker hover shade, '
        'neutral background (#f6f7f9-like), white surfaces, text and muted-text colours, success/warning/danger colours, '
        'radius 10-14px, a soft shadow, and a spacing scale. Typography: font-family "Assistant", "Rubik", system-ui, '
        'sans-serif (Hebrew-friendly; you may add <link> to Google Fonts for Assistant/Rubik), base 16px, clear heading '
        'sizes. FOR AN APP OR DASHBOARD, layout: a header bar with the product name and a one-line description; content '
        'centred with max-width about 1100px; each form and list inside a card (surface, radius, shadow, padding '
        '20-24px) with a card title. '
        'Forms: labels above inputs, inputs full-width with padding 10-12px, 1px border, radius, visible focus ring in '
        'the primary colour; group fields in a responsive grid. Buttons: primary (filled primary colour, white text), '
        'secondary (outline) and danger (red) styles with hover, focus-visible and disabled states; never unstyled. '
        'Tables: full width, header row with tinted background, zebra rows, comfortable padding, numbers aligned, and on '
        'phones the table scrolls horizontally inside its card. Status values as coloured pill badges (e.g. open/done, '
        'late). Messages: success/error banners with the semantic colours, not plain text. Responsive: one column under '
        '640px (@media), touch-friendly sizes. Accessibility: contrast at least 4.5:1, focus outlines kept. For RTL, use '
        'logical properties (margin-inline-start, padding-inline) so the layout mirrors correctly. '
        'FOR A BUSINESS OR CONTENT SITE the app layout above (a header bar, a card around every list) does NOT apply; '
        'instead, every one of these holds. '
        '(1) Navigation: a sticky header (position: sticky; top: 0) with the business name and 3 to 6 anchor links '
        '(<a href="#section-id">) to sections that exist on the page; on a phone the links collapse into a hamburger '
        'button (a real <button>) that carries aria-expanded (false/true, toggled by script), aria-controls and an '
        'accessible name, and the menu is reachable by keyboard. A site with no nav menu is rejected. '
        '(2) Type scale: h1 and h2 differ by a ratio of at least 1.4 (e.g. h1 3rem, h2 2rem or less), h1 is at least '
        '32px on a phone, and the business name (wordmark) is never italic. '
        '(3) Menu, price list and service items are COMPACT ROWS (name, dotted or thin divider, price; one line each), '
        'never one big card per item; cards are only for a few (up to 4) feature blocks. An empty card (a box with a '
        'title and no text or image) is never shipped. '
        '(4) Calls to action: exactly one filled primary CTA per view (the primary colour, white text); the secondary '
        'CTA is an outline button (transparent, 1-2px border), never a second filled button. '
        '(5) A floating button (WhatsApp, call) is small, fixed to a corner with inset-inline-end and bottom spacing, '
        'and the page keeps bottom padding at least as tall as it, so it never covers text, prices, forms or the '
        'footer. '
        '(6) Section rhythm: alternate the section backgrounds (surface, tinted, surface, dark or primary band); never '
        'three consecutive sections with the same background colour, and give each section 64-96px of vertical space. '
        '(7) A full footer: the business name, a repeat of the nav links, the address, the phone and e-mail as links '
        '(tel:, mailto:), opening hours when given, and a copyright line with the year. '
        '(8) Latin text inside right-to-left copy (an @instagram handle, an e-mail address, a URL, a Latin brand) is '
        'wrapped in <bdi dir="ltr">...</bdi>, so punctuation and the @ sign do not flip.'),
    checklist=('The page has a coherent colour palette, header, cards, styled inputs/buttons/tables and status badges.',
               'It works on a phone width (single column, table scrolls), with visible focus and readable contrast.',
               'A business or content site has a sticky header nav of 3-6 anchors with a hamburger (aria-expanded) on '
               'a phone, an h1:h2 ratio of at least 1.4, compact rows for menu and prices, one filled CTA, a floating '
               'button that covers nothing, no three equal-background sections in a row, a full footer, and Latin '
               'handles in <bdi dir="ltr">.'),
    static_checks=(_styled_page,),
    owner_checks=_checks.VISUAL_DESIGN,
)


# CEO 2026-11-08 ("skills precise at world-class programmer level, really tied to what each model does"): the pack
# above is product quality only. Founder build bld_ca727ba7 showed what the stations themselves lacked: a chained
# acceptance plan whose first capture failed took three checks with it, the repair answer explained instead of
# patching, and the weekly view was an unfiltered list. These skills describe HOW each station works.

ACCEPTANCE_PLAN = Skill(
    key='skill.acceptance_plan', version='1',
    purpose='The web_saas_acceptance plan proves the approved criteria against the real app, step by step, without '
            'false failures.',
    boundaries='The plan in .omni/project.json; not product code.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Acceptance plan (how a senior QA engineer writes it): each step is one HTTP request whose expectation is '
        'derived from the code you wrote, never guessed. Order steps as a story: read -> create -> read back -> '
        'update -> delete -> confirm gone. Prefer data the plan creates itself over seed rows: create the record, '
        'capture its id from THAT response ("capture": {"item_id": "id"}), then use ${item_id}. When you capture from a '
        'list, the response must be a JSON array or an object holding one, and the path must exist in it ("[0].id" for '
        'a top-level array, "items[0].id" for {"items": [...]}); a capture that does not resolve fails every later step '
        'that uses the variable. Assert what the criterion is about (status plus one or two expect_json_contains keys '
        'whose values you control), not incidental fields such as generated timestamps. Dates: ${today} or '
        '${date_plus_N}, never a fixed calendar date. Test data obeys every rule of the field it fills, also in a '
        'security step: a hostile name such as "<b>x</b>\' OR 1=1" stays within the length and format limits, so the '
        'step proves safe storage and not a length error. A step that needs a record in a particular state (a class that '
        'has not started, a slot with room) creates that record itself or reads it from a filtered list, never assumes '
        'that seed row 1 is in that state. Every acceptance id appears on at least one step of a kind that '
        'really exercises it; before answering, walk the plan once against your own handlers and fix any step that '
        'your code would answer differently.'),
    checklist=('Every capture path resolves in the response the step receives.',
               'Each acceptance id is covered by a step that exercises it end-to-end.'),
)

TEST_DESIGN = Skill(
    key='skill.test_design', version='1',
    purpose='The repository tests prove the acceptance criteria and fail for the right reason.',
    boundaries='tests/ only; the sandbox rules (stdlib + pytest, loopback, 180 s) stay as stated.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Tests: one test function per acceptance criterion, named after it (test_a2_register_for_class), plus one '
        'invalid-input test per form. Each test sets DATA_DIR to tmp_path BEFORE importing or starting the app, so the '
        'database starts empty and tests do not depend on each other or on order. Arrange the data the test needs '
        'through the public API, act once, then assert status AND body. Start the server once per module with a fixture '
        '(port 0, daemon thread, shutdown in teardown). A test that fails must print what it got: assert with a '
        'message containing the status and the first 300 characters of the body. Never weaken an assertion to make it '
        'pass; fix the product.'),
    checklist=('Every acceptance criterion has a test that would fail if the behaviour broke.',
               'Tests are independent: each uses its own empty DATA_DIR.'),
)

REPAIR_METHOD = Skill(
    key='skill.repair_method', version='1',
    purpose='A repair round finds the root cause of each failure and changes exactly the code that causes it.',
    boundaries='Repair and evolution rounds; does not change the approved scope.',
    roles=(ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Repair method (how a senior engineer debugs): 1) Read every failure and its evidence; group failures that '
        'share one cause (a crash in init_db() fails every test: fix that first). 2) For each group find the exact file '
        'and function from the traceback or the failing request, and read that code in the repository you were given. '
        '3) Decide whether the product, the test, or the acceptance step is wrong: the approved acceptance text is the '
        'authority -- fix the product when it disagrees. A test the builder wrote is NOT yours to rewrite: the platform '
        'accepts only a change of an EXPECTED VALUE (the same assert line with different literals, or a literal added to '
        'or removed from a `for x in (...)` tuple that feeds asserts) and reverts every other test edit; a test of the '
        'customer\'s phone, price, address or hours is never edited. A test that names a path or variable the product '
        'does not have (e.g. a capture path missing from the response) is a product that lacks it: add it to the '
        'application. When you are sure the test itself is wrong in a way you may not edit, change nothing in it and say '
        'so in your note. 4) Make the '
        'smallest change that removes the cause, keep every behaviour that already passed, and return each changed '
        'file in full. 5) Before answering, re-run the failing step in your head against the new code. If the previous '
        'round changed nothing (NO_PROGRESS), your diagnosis was wrong: pick a different cause. Never put the '
        'explanation outside the JSON.'),
    checklist=('Each failure group was traced to code and changed there.',
               'Nothing that passed before was removed or weakened.'),
)

SECURITY_BASICS = Skill(
    key='skill.security_basics', version='1',
    purpose='The product is safe by default: no injection, no leaked secrets, no unsafe trust in the client.',
    boundaries='Application code; platform sign-in rules stay with the platform.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Security basics: every SQL statement uses parameters (?), never string formatting; user input never reaches '
        'a shell, eval/exec, open() of a client-chosen path, or a redirect target without an allow-list. No secret, '
        'key or password in code, HTML or logs; read configuration from os.environ. The quality gate blocks a quoted '
        'password/token/secret/api_key value of 8+ characters in application code and names the file and line; a sign-in '
        'test uses a throwaway test password of fewer than 16 characters, defined once as a constant at the top of the '
        'test file (never a long token-like value, never a key), and the test must not read a real credential. The server re-checks every rule '
        'the page checks (prices, capacity, ownership) and never trusts ids or roles sent by the client. Answer errors '
        'with a short message, never a traceback. Send Content-Type on every response and "X-Content-Type-Options: '
        'nosniff" on HTML and JSON.'),
    checklist=('All SQL is parameterised; no secrets in the repository; errors show no traceback.',
               'Server re-validates every client-side rule.'),
    static_checks=(_sql_string_formatting,),
)

SPEC_PRECISION = Skill(
    key='skill.spec_precision', version='1',
    purpose='Every requirement is concrete enough that two engineers would build the same behaviour.',
    boundaries='The architect specification; not code.',
    roles=(ROLE_ARCHITECT, ROLE_REVIEWER),
    guidance=(
        'Specification precision (how a senior product architect writes it): turn every phrase of the request into '
        'observable behaviour with its boundaries. A time view names its window ("weekly schedule" = the classes of the '
        'current week, Sunday 00:00 to Saturday 23:59 Asia/Jerusalem unless the request says otherwise, with previous/next '
        'week navigation), a list names its order and filter, a limit names what happens when it is reached (full class '
        '-> waitlist or a 409 with a message), and every state change names who may do it. Each acceptance criterion '
        'states the input, the action and the exact observable result, so its test is obvious. Do not leave a word such '
        'as "manage", "track" or "schedule" without saying which screens and actions it means.'),
    checklist=('Every view states its window, order and filter; every limit states its outcome.',),
)

# CEO 2026-11-08 23:04 ("10-20 world-class skills that close every corner"): the remaining corners of a product a
# senior team would never ship without. Family-specific skills say when they apply in their first words, because the
# guidance is part of a fixed system prompt for every product.

API_DESIGN = Skill(
    key='skill.api_design', version='1',
    purpose='The JSON API is predictable: consistent resources, shapes and status codes.',
    boundaries='HTTP API of the generated app; not the page layout.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'API design: resources under /api/<plural-noun> -- GET list, GET /<id>, POST create, PUT/PATCH update, DELETE. '
        'A list endpoint returns a JSON array of objects (or {"items": [...], "total": n} when paginated -- pick one '
        'shape for every list and say it in the acceptance plan); every object carries its integer "id". POST answers '
        '201 with the created object, PUT/PATCH 200 with the updated object, DELETE 204 (or 200 with {"ok": true}); '
        'bad input 400, missing 404, conflict 409, not allowed 403, all with {"error": "<readable message>"} in the '
        'request language. Query filters are named parameters (?week=2027-01-10&status=open), validated like body fields. '
        'JSON keys are snake_case and identical between create, read and list responses.'),
    checklist=('Every list has one documented shape and every object has an id.',
               'Status codes follow 201/200/204/400/404/409 with a readable error body.'),
)

DATA_MODEL = Skill(
    key='skill.data_model', version='1',
    purpose='The stored data has a clear schema that cannot drift into an inconsistent state.',
    boundaries='Storage schema and its creation; not business screens.',
    roles=(ROLE_ARCHITECT, ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Data model: one SQLite file under DATA_DIR, schema created idempotently at startup (CREATE TABLE IF NOT EXISTS, '
        'then additive ALTER TABLE guarded by a PRAGMA table_info check -- never drop user data). Every table has '
        'INTEGER PRIMARY KEY id, created_at (UTC ISO), and NOT NULL / CHECK / UNIQUE / FOREIGN KEY constraints that '
        'mirror the business rules (PRAGMA foreign_keys=ON on every connection). Add an index for every column used to '
        'filter or join. Store money as integers, times as UTC ISO, enums as TEXT with a CHECK list. Seed data only when '
        'the request asks for example content (or a working demo needs it), dated relative to the moment the app starts '
        '(today + N days, never a fixed calendar date, so it never lies in the past), and never in a way tests depend '
        'on: tests create their own rows. The '
        'architect names the entities and their relations in the summary so the generator builds the same model.'),
    checklist=('Constraints in the schema mirror the business rules; foreign keys are enforced.',
               'Startup on an existing database keeps its data.'),
)

ERROR_RESILIENCE = Skill(
    key='skill.error_resilience', version='1',
    purpose='The app starts reliably, never crashes on bad input, and says what went wrong.',
    boundaries='Runtime behaviour of the server; not product features.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Resilience: read PORT and DATA_DIR from the environment, create DATA_DIR, initialise the schema, then listen on '
        '0.0.0.0 -- in that order, and fail with one clear log line if a step fails. Every request handler is wrapped: an '
        'unexpected exception is logged with a short request id and answered 500 {"error": "...", "request_id": "..."} '
        'in the request language, never a traceback page and never a dropped connection. Parse JSON bodies defensively '
        '(missing/invalid body -> 400). Log one line per request (method, path, status, ms) to stdout. The page handles '
        'a failed fetch by showing the error in its status area and keeping the user\'s input.'),
    checklist=('No request can crash the server; errors are JSON with a readable message.',
               'Startup order: env -> data dir -> schema -> listen.'),
    owner_checks=_checks.ERROR_RESILIENCE,
)

ACCESSIBILITY = Skill(
    key='skill.accessibility', version='1',
    purpose='Everyone can use the product: keyboard, screen reader, zoom and colour-blind users.',
    boundaries='Markup and interaction semantics; visual style stays with skill.visual_design.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Accessibility (WCAG 2.2 AA): semantic HTML first -- header/nav/main/footer, one h1, headings in order, '
        '<button> for actions and <a href> for navigation, <table> with <th scope> for tabular data. Every input has a '
        '<label for>, required fields have aria-required and the error text is linked with aria-describedby; the status '
        'area is role="status" aria-live="polite". Everything works with the keyboard alone in a logical order, with a '
        'visible focus ring; dialogs (if any) trap and return focus and close on Escape. Images have alt text (empty for '
        'decoration). Colour is never the only signal (badges have text), contrast is at least 4.5:1, and the layout '
        'survives 200% zoom and 320px width without horizontal page scroll. To hide something from the eye but keep it '
        'for screen readers (a skip link, a field label), give it class="visually-hidden" with exactly this rule: '
        + VISUALLY_HIDDEN + '. Never hide anything by moving it off-screen (left, right, margin or text-indent of '
        '-999px or more): on a right-to-left page the whole page then scrolls sideways by that much.'),
    checklist=('Every input has a label; status messages are announced (role="status").',
               'All actions are reachable and usable with the keyboard; focus is visible.'),
    static_checks=(_unlabelled_inputs, _images_without_alt),
)

PERFORMANCE_BASICS = Skill(
    key='skill.performance_basics', version='1',
    purpose='The product stays fast with real amounts of data and on a phone connection.',
    boundaries='Server queries and page weight; not infrastructure.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_REVIEWER),
    guidance=(
        'Performance: no query inside a loop over rows (one JOIN or one IN query instead); lists over 50 rows are '
        'paginated or filtered server-side (a week, a page, a search), never sent whole and filtered in the page. The '
        'page is one HTML document with inline CSS/JS under ~150 KB, no blocking third-party scripts, images sized to '
        'their box and lazy-loaded below the fold. Fetch the data a screen needs in one or two requests, and re-render '
        'only the list that changed after an action.'),
    checklist=('No per-row queries; long lists are paginated or filtered on the server.',),
)

COPY_QUALITY = Skill(
    key='skill.copy_quality', version='1',
    purpose='Every word in the product reads as if a professional copywriter of that business wrote it.',
    boundaries='User-facing text; not code identifiers.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Copy: write real, specific text for the business in the request -- never lorem ipsum, "Item 1", "Test", '
        '"Your company" or English leftovers in a Hebrew product. Natural, correct Hebrew (or the request language), '
        'addressed consistently (plural or gender-neutral imperative in Hebrew UI: "הירשמו", "שמרו"). Buttons are verbs '
        'that say the outcome ("הרשמה לשיעור", not "שלח"); empty states say what to do next; errors say what happened '
        'and how to fix it, without blame or codes. Use the names, prices, hours and details the customer gave exactly; '
        'where a detail is missing, leave that line out of the public page (no "[כתובת הסטודיו]" placeholders, no '
        'invented facts); if the owner must fill it, put it in an owner-only settings field. Never invent a phone or '
        'WhatsApp number, a street address, an e-mail, or testimonials with customer names: show only those the '
        'request gives; without a number, a WhatsApp/phone button is left out (CEO 2026-11-09). Testimonials: only '
        'those the request gives, quoted as given. When the request asks for reviews but gives none, leave that '
        'section out (the owner adds real ones later); if a sample is shown instead, its heading carries '
        '"(לדוגמה)" and it names no person -- no invented first names (2026-11-21: the generator and the reviewer '
        'read the same rule).'),
    checklist=('No placeholder, English leftover or invented business fact appears in the product.',
               'No phone number or address that the request did not give; no testimonial that the request did not '
               'give unless its heading says "(לדוגמה)" and it names no person.',
               'Buttons name their outcome; errors say how to fix the problem.'),
    static_checks=(_placeholder_copy, _invented_contact),
)

LANDING_CONVERSION = Skill(
    key='skill.landing_conversion', version='1',
    purpose='A website or landing page turns visitors into leads: clear offer, trust and one obvious next step.',
    boundaries='ONLY content/marketing sites and landing pages; web apps ignore this skill.',
    roles=(ROLE_ARCHITECT, ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'ONLY for a website or landing page (CONTENT-ONLY or marketing pages) -- skip for apps: structure the page as '
        'hero (who it is for + the main promise in one line + the primary call to action), benefits (3-4, concrete), '
        'proof (testimonials, numbers, logos -- only those the customer gave), offer/prices exactly as given, FAQ that '
        'answers real objections, and a final call to action; the same primary action (call, WhatsApp, form) is visible '
        'on a phone without scrolling and repeated at the end. SEO basics in <head>: a unique <title> under 60 '
        'characters, meta description under 160, lang/dir, Open Graph title/description, canonical-friendly clean '
        'URLs, one h1, and structured data (JSON-LD LocalBusiness) when an address or hours were given. It looks '
        'professional, not like a bare page (the owner, 2026-11-19): at least four separate <section> blocks; a hero with '
        'a visual (the image 148AI provides, in an <img>: when one is provided the hero is never an inline SVG or a CSS drawing in '
        'its place; only when none is provided, an inline SVG / CSS background); services or benefits as a grid of cards, each '
        'with a short title and one line; a numbers or trust strip only from facts the customer gave; a consistent '
        'type scale, generous spacing, and one accent colour used for the actions.'),
    checklist=('The main call to action is visible above the fold on a phone and repeated at the end.',
               'At least four sections, a hero visual, and services shown as a grid of cards.',
               'Title, meta description and Open Graph tags are present and specific.'),
)

GAME_2D = Skill(
    key='skill.game_2d', version='1',
    purpose='A 2D browser game that is fun, fair, responsive and verifiable.',
    boundaries='ONLY when the request is a game; every other product ignores this skill.',
    roles=(ROLE_ARCHITECT, ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'ONLY for a game -- skip for every other product: GET / serves the game as one HTML page with a <canvas> and '
        'inline JavaScript (no libraries). Use a fixed-timestep loop (requestAnimationFrame + accumulator, update at 60 '
        'Hz, render each frame) so speed is the same on every device; scale the canvas to the screen with '
        'devicePixelRatio while game logic uses fixed world units. Clear states: menu -> playing -> paused -> game over, '
        'with restart; pause on blur. Controls for keyboard AND touch (on-screen buttons or swipe), shown on the menu. '
        'Difficulty ramps gradually; collisions use axis-aligned boxes or circles, generous to the player. Put levels, '
        'speeds and scoring in one JSON config served at /api/game-config so it can be checked and tuned; the server keeps '
        'high scores (POST /api/scores validates name length and that the score is a non-negative integer within the '
        'config maximum, GET returns the top 10). The architect writes acceptance on what HTTP can prove: the page has '
        'the canvas and the controls text, the config endpoint, and the score rules. Sound only after a user gesture, '
        'with a mute button.'),
    checklist=('The game has menu, play, pause and game-over states, keyboard and touch controls.',
               'Scores are validated on the server; the config is served as JSON.'),
)

CODE_STRUCTURE = Skill(
    key='skill.code_structure', version='1',
    purpose='The repository is split so every file can be read, reviewed and repaired whole.',
    boundaries='File layout of the generated repository; not features.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION),
    guidance=(
        'Code structure (how a senior engineer lays out a small product): no file over about 600 lines or 25,000 '
        'characters. Split by responsibility: app.py (start-up and routing only), db.py (schema and queries), '
        'api.py or handlers/ (one function per endpoint), rules.py (business rules as pure functions -- easy to unit '
        'test), and static/ for the page (index.html, app.js, styles.css served by the app). Pure functions for every '
        'rule (capacity, overlap, price) so tests call them directly as well as over HTTP. A repair changes the file '
        'that owns the behaviour and returns only the files it changed. requirements.txt lists runtime packages only '
        '(never pytest or other test tools: the sandbox provides them) and stays empty when the stdlib is enough.'),
    checklist=('No file is so large that it cannot be reviewed whole; rules live in pure functions.',),
)

# Names that exist only for flag site_auth_v2. omni_prod/pipeline_identity.py strips exactly these (and `if FLAG:`
# blocks) before comparing with the baseline, and fails if any of them is referenced outside a flag block.
_FLAG_ONLY = {'site_auth_v2': ('_auth_source_rules', 'SITE_AUTH')}


@reads_source('password hashing and secrets in logs/URLs are server code; the served page never shows them')
def _auth_source_rules(repository: dict, context: dict) -> list[StaticFinding]:
    """skill.site_auth (flag site_auth_v2): a product with sign-in hashes passwords with a memory-hard KDF and never
    puts a password or token in a log line or a URL."""
    out = []
    files = {p: t for p, t in _text_files(repository).items() if p.endswith('.py') and not p.startswith('tests/')}
    signin = any(re.search(r'password', t, re.I) and re.search(r'/(?:auth/)?(?:login|signin|signup|register)', t)
                 for t in files.values())
    if not signin:
        return out
    joined = '\n'.join(files.values())
    if not re.search(r'hashlib\.scrypt\(|argon2', joined):
        weak = re.search(r'hashlib\.(?:md5|sha1|sha256|sha512)\([^)]*password', joined, re.I)
        out.append(StaticFinding('skill.site_auth', 'blocking', '(server code)',
                                 'passwords are not hashed with a memory-hard KDF' + (' (a plain hash is used)' if weak else ''),
                                 'hash with hashlib.scrypt(password, salt=os.urandom(16), n=2**14, r=8, p=5, dklen=32) '
                                 'and compare with hmac.compare_digest'))
    for path, text in files.items():
        for n, line in enumerate(text.splitlines(), 1):
            if re.search(r'(?:print|log(?:ger)?\.\w+|logging\.\w+)\([^)]*\b(password|token|sid)\b', line, re.I):
                out.append(StaticFinding('skill.site_auth', 'blocking', f'{path}:{n}',
                                         'a password or session token is written to a log', 'never log credentials'))
            if re.search(r'[?&](password|token)=', line, re.I):
                out.append(StaticFinding('skill.site_auth', 'blocking', f'{path}:{n}',
                                         'a password or token travels in a URL', 'send it in the POST body only'))
    return out


# Work order 001 (Michael 2026-11-10), mapped to this codebase: hardened sign-in for every product with accounts.
# Argon2id needs a third-party package and the preview runtime is stdlib-only (founder decision 2026-10-07 #25), so
# the KDF is scrypt with OWASP's equal-strength profile (n=2**14, r=8, p=5, 16 MiB) until that decision changes.
SITE_AUTH = Skill(
    key='skill.site_auth', version='1',
    purpose='Sign-in that cannot embarrass the customer: passwords, sessions and limits done the safe way.',
    boundaries='Products with user accounts; content-only and no-login products have no sign-in at all.',
    roles=(ROLE_GENERATOR, ROLE_REPAIR, ROLE_EVOLUTION, ROLE_REVIEWER),
    guidance=(
        'Sign-in (only when the product has accounts): the e-mail is the identity, stored lower-cased and unique. '
        'Passwords: salt=os.urandom(16), hashlib.scrypt(password.encode(), salt=salt, n=2**16, r=8, p=1, dklen=64, '
        'maxmem=128*1024*1024), stored as one string "scrypt$65536$8$1$<salt hex>$<hash hex>"; verify by reading n, r, '
        'p and the salt FROM that string and compare with hmac.compare_digest; never store or log the password. '
        'Sessions: an opaque token from '
        'secrets.token_urlsafe(32), stored only as sha256(token); cookie "__Host-sid=<token>; HttpOnly; Secure; '
        'SameSite=Lax; Path=/" with no Domain, valid 30 days; on every login issue a NEW token and delete the old '
        'one (rotation); changing the password deletes all of that user\'s sessions; logout DELETES the session row on '
        'the server (clearing the cookie is not enough: the old token must answer 401). Endpoints: POST /auth/signup '
        '(201 + session; 400 bad input; 409 e-mail exists -- a documented choice: without e-mail sending, "200 always" '
        'would be a lie; the privacy note says sign-up reveals whether an account exists), POST /auth/login (200 + '
        'session; 401), POST /auth/logout (204), GET /auth/me (200 or 401), POST /auth/reset/request (always 202, even for an unknown e-mail -- never '
        'reveal who is registered; no e-mail is sent: a stub), POST /auth/reset/confirm (200; 400/401). One error '
        'text for a wrong e-mail or a wrong password ("אימייל או סיסמה שגויים" in Hebrew). Rate limits in memory: '
        'at most 5 requests per minute per client and 20 per hour per account on signup, login and reset/*; the '
        'next one answers 429 with a Retry-After header. Who the client is: deny by default -- if the socket peer is not '
        'in TRUSTED_PROXIES (environment, comma-separated IPs/CIDRs, default "127.0.0.1/32,::1/128" -- the platform '
        'proxy) ignore X-Forwarded-For and count the peer. If it is trusted, walk X-Forwarded-For from the RIGHT, skip '
        'every trusted hop, and count the first untrusted address (the left-most entries are written by the client and '
        'can be forged). Use ipaddress.ip_address/ip_network for the comparison. Behind the proxy every visitor shares '
        'its IP, so counting the peer would block everyone at once. No password or token in a URL or a log line. The sign-in '
        'form: every field has a visible <label>, an error message element referenced by the field\'s '
        'aria-describedby, focus moves to the first wrong field, and the form fits 320px wide at 140% zoom.'),
    checklist=('Passwords: scrypt n=2**16 r=8 p=1 dklen=64 stored as scrypt$65536$8$1$salt$hash (or Argon2id), '
               'constant-time compare; no credential in logs or URLs.',
               'Session cookie is __Host-sid with HttpOnly, Secure, SameSite=Lax, Path=/; a new token on every login; '
               'logout deletes the session on the server.',
               'The 6th login attempt within a minute from one client answers 429, counted per client behind the '
               'trusted proxy; wrong e-mail and wrong password give the same error.',
               'The sign-in form has labels, aria-describedby errors, focus on the wrong field, and fits 320px at 140%.'),
    static_checks=(_auth_source_rules,),
)

WEB_SKILLS: tuple[Skill, ...] = (REQUEST_FIDELITY, FORM_VALIDATION, UI_STATES, TEXT_LOCALE, DATA_INTEGRITY, VISUAL_DESIGN,
                                   SPEC_PRECISION, ACCEPTANCE_PLAN, TEST_DESIGN, REPAIR_METHOD, SECURITY_BASICS,
                                   API_DESIGN, DATA_MODEL, ERROR_RESILIENCE, ACCESSIBILITY, PERFORMANCE_BASICS,
                                   COPY_QUALITY, LANDING_CONVERSION, GAME_2D, CODE_STRUCTURE)
# The flag is read in omni_prod/feature_flags.py only; with it off WEB_SKILLS is exactly the baseline tuple.
from .feature_flags import SITE_AUTH_V2 as _SITE_AUTH_V2  # noqa: E402
if _SITE_AUTH_V2:
    WEB_SKILLS = WEB_SKILLS + (SITE_AUTH,)


def skills_for(role: str, skills: tuple[Skill, ...] = WEB_SKILLS, kind: str | None = None) -> tuple[Skill, ...]:
    """The skills of `role`; a skill with `kinds` only for a call of one of those kinds (a call with no kind loads none of them)."""
    return tuple(s for s in skills if role in s.roles and (not s.kinds or kind in s.kinds))


def guidance_for(role: str) -> str:
    return guidance_for_kind(role, None)


def guidance_for_kind(role: str, kind: str | None, skills: tuple[Skill, ...] = WEB_SKILLS) -> str:
    chosen = skills_for(role, skills, kind)
    if not chosen:
        return ''
    return ' Product quality skills (' + ', '.join(f'{s.key}@{s.version}' for s in chosen) + '): ' + \
        ' '.join(s.guidance for s in chosen)


# ---- the website crew's design skills (the owner, 2026-12-12: "no generic output"; docs/v10 truth map, section 4.4) --------
# Same Skill class, same guidance/evidence path as WEB_SKILLS; a second tuple only because WEB_SKILLS is bounded at 20 by
# tests/test_build_reliability_20261108.py and these load for the crew's stations by task kind, not on every call.
# A skill here is CONNECTED only through the build's own evidence (skill_effect), never through this tuple.
MET, NOT_MET, NOT_MEASURABLE, NOT_RUN = 'MET', 'NOT_MET', 'NOT_MEASURABLE', 'NOT_RUN'
_HEBREW_LETTER = re.compile(r'[\u0590-\u05FF]')
_TEXT_SELECTOR = re.compile(r'^(?:h[1-6]|p|li|body|blockquote)$|(?:title|heading|lead)[\w-]*$')
_TEXT_TOKEN = re.compile(r'var\(--text-(\d+)\)')


def _last_compound(selector: str) -> str:
    parts = _split_top(selector, ' \t\n>+~')
    return re.sub(r'::?[\w-]+(?:\([^)]*\))?$', '', parts[-1]) if parts and parts[-1] else ''


def _design_rules(css: str) -> list[dict]:
    from .site_content import css_guard
    return [r for r in css_guard.rules(css) if 'declarations' in r]


_DIRECTION = re.compile(r'\[\s*data-direction\s*=\s*["\']?([\w-]+)["\']?(?:\s+[is])?\s*\]', re.I)
_NOT = re.compile(r':not\((?:[^()]|\([^()]*\))*\)', re.I)


def _directions_of(selector: str) -> list[str | None]:
    """The art directions a selector belongs to (`[data-direction="x"]`, any case, an `i` flag allowed), every one it names:
    `:is([data-direction="a"], [data-direction="b"])` is for both. A `:not(...)` names the directions the rule is NOT for, so what
    is inside it is not read. [None] when the selector names none."""
    found = [m.group(1).lower() for m in _DIRECTION.finditer(_NOT.sub('', selector))]
    return list(dict.fromkeys(found)) or [None]


HIERARCHY_TARGET = 1.4      # what the skill asks of the model (VISUAL_DESIGN's own rule for a business site)
HIERARCHY_FLOOR = 1.25      # below it the headings are flat: the library's own lowest accepted pair (its elegant direction 72/56 = 1.29, a phone 40/32 = 1.25)


# DECLARED LIMITS of the hierarchy measure (the review of #848, SF2 and SF3; it only informs and forces nothing, so they are stated, not fixed):
#   SF2  the cascade is not replayed. A rule for an art direction beats the base rule in specificity, whatever the order of the sheet; the
#        measure lets a direction's own size win over the base size of the same block, which is the usual case, and does not model the
#        exceptions (a later, more specific base rule that wins again, or a direction rule that sets only one of the two headings).
#   SF3  the base group is judged as if it were a page of its own. In the library every page carries a `data-direction`, so the base
#        sizes are only what a direction does not override; a base pair that is flat while every direction is clear reads NOT_MET for
#        the base (tests/test_crew_design_skills.py holds this, so that changing it is a decision).
def _measure_hierarchy(css: str, hebrew: bool) -> dict:
    """Visual hierarchy of the design layer: where one block of rules (the top level, or one @media) sets the font-size of both
    h1 and h2 as type tokens, the h1 is clearly larger than the h2: the skill asks 1.4 times (VISUAL_DESIGN's ratio for a business
    site), and the measure says NOT_MET only below the floor of 1.25, the lowest pair the library itself ships (its elegant direction is
    72 over 56, 1.29). MET when any block that sets both reaches the floor (a mobile-first sheet keeps small sizes at the top and the
    large ones under min-width); NOT_MET only when every block that sets both misses it. A `[data-direction="x"]` rule belongs to that art direction alone: each
    direction is judged on its own sizes, over the sizes the base rules give in the same block (directions are alternatives of one
    page, never merged), and one direction that misses in every block is NOT_MET. Sizes that are not a type token (clamp, em) are
    not read."""
    sizes: dict[tuple[str, str | None], dict[str, int]] = {}
    for r in _design_rules(css):
        for sel in _split_top(r['selector'], ','):
            m = re.match(r'^h([12])(?![\w-])', _last_compound(sel))
            if not m:
                continue
            for prop, value in r['declarations']:
                t = _TEXT_TOKEN.fullmatch(value.strip()) if prop == 'font-size' else None
                if t:
                    for direction in _directions_of(sel):
                        sizes.setdefault((r['context'], direction), {})['h' + m.group(1)] = int(t.group(1))
    per_direction: dict[str | None, dict[str, float]] = {}
    for (context, direction), own in sizes.items():
        effective = dict(own) if direction is None else {**sizes.get((context, None), {}), **own}
        if 'h1' in effective and 'h2' in effective:
            per_direction.setdefault(direction, {})[context] = effective['h1'] / effective['h2']
    if not per_direction:
        return {'status': NOT_MEASURABLE, 'detail': 'the design layer sets no type-token font-size on both h1 and h2 in one block (the base layer decides)'}

    def shown(direction):
        ratios = per_direction[direction]
        label = f'direction {direction}: ' if direction else ''
        return label + ', '.join(f"{c or 'top level'} {x:.2f}" for c, x in ratios.items())
    failing = [d for d, ratios in per_direction.items() if not any(x >= HIERARCHY_FLOOR for x in ratios.values())]
    if not failing:
        reaches = all(any(x >= HIERARCHY_TARGET for x in ratios.values()) for ratios in per_direction.values())
        note = '' if reaches else f' (above the floor {HIERARCHY_FLOOR}, under the {HIERARCHY_TARGET} the skill asks)'
        return {'status': MET, 'detail': 'h1 over h2: ' + '; '.join(shown(d) for d in per_direction) + note}
    return {'status': NOT_MET, 'detail': f'h1 over h2 under {HIERARCHY_FLOOR} in every block that sets both: ' + '; '.join(shown(d) for d in failing)}


def _tracking_em(value: str) -> float:
    """Positive letter-spacing in em (px counted at 16px); 0 for normal, zero, negative or inherited values (a tight negative
    tracking on a Latin wordmark or a heading is not the Hebrew problem). An unreadable value counts as visible tracking.
    Up to 0.05em is optical fine-tuning nobody sees as tracking."""
    if value in ('normal', '0', 'inherit', 'initial', 'unset', 'revert'):
        return 0.0
    m = re.fullmatch(r'(-?\d*\.?\d+)(em|rem|px)', value)
    if not m:
        return 1.0
    n = float(m.group(1))
    return max(0.0, n / 16 if m.group(2) == 'px' else n)


def _measure_hebrew_typography(css: str, hebrew: bool) -> dict:
    """Hebrew has no italics, no capitals and no letter-spaced words: on a Hebrew page the text rules set no italic and no
    letter-spacing above 0.05em, and body copy keeps a line-height of at least 1.4."""
    if not hebrew:
        return {'status': NOT_MEASURABLE, 'detail': 'the page has no Hebrew text'}
    bad: list[str] = []
    for r in _design_rules(css):
        if any(w in r['selector'] for w in ('::before', '::after')):
            continue
        texty = [sel.strip() for sel in _split_top(r['selector'], ',') if _TEXT_SELECTOR.search(_last_compound(sel))]
        if not texty:
            continue
        for prop, value in r['declarations']:
            v = value.strip().lower()
            if prop == 'font-style' and v in ('italic', 'oblique'):
                bad.append(f'{texty[0]}: italic')
            elif prop == 'letter-spacing' and _tracking_em(v) > 0.05:
                bad.append(f'{texty[0]}: letter-spacing {v}')
            elif prop == 'line-height' and re.fullmatch(r'\d*\.?\d+', v) and float(v) < 1.4 \
                    and any(re.match(r'^(?:p|li|body|blockquote)$', _last_compound(x)) for x in texty):
                bad.append(f'{texty[0]}: line-height {v}')
    if not bad:
        return {'status': MET, 'detail': 'no italic, no visible letter-spacing and no tight body line-height on a text rule'}
    return {'status': NOT_MET, 'detail': '; '.join(sorted(set(bad))[:4])}


VISUAL_HIERARCHY = Skill(
    key='skill.visual_hierarchy', version='1',
    purpose='A visitor knows in a second what to read first, second and third.',
    boundaries='The look of the page only: never a new fact, a new colour outside the palette or a hidden fact.',
    roles=(ROLE_PAGE_DEVELOPER, ROLE_PAGE_REVIEWER), kinds=('frame', 'opening', 'offer', 'review'),
    guidance=(
        'Visual hierarchy. One thing is first on every screen: the h1 is the largest text by at least 1.4 times the h2, the '
        'h2 clearly above the body, and the one filled call to action is the only filled button in view. Make the order with '
        'size, weight and space together, never with colour alone; give the first thing more empty space around it than the '
        'second. Refuse two elements of equal weight competing for the first look.'),
    checklist=('The h1 is at least 1.4 times the h2 on the type scale.', 'One filled call to action per view.',
               'The eye has one order to follow: first, second, third.'),
    measure=_measure_hierarchy,
)

HEBREW_TYPOGRAPHY = Skill(
    key='skill.hebrew_typography', version='1',
    purpose='Hebrew text is set the way a Hebrew typographer would set it.',
    boundaries='Type of Hebrew text only; never changes words, facts or the page direction.',
    roles=(ROLE_PAGE_DEVELOPER, ROLE_PAGE_REVIEWER), kinds=('frame', 'opening', 'offer', 'proof', 'contact', 'review'),
    guidance=(
        'Hebrew typography. Hebrew has no italics and no capitals: never set Hebrew text italic or oblique, never add '
        'letter-spacing to it (it breaks the word shape), and use weight and size for emphasis. Body copy needs more air '
        'than Latin: line-height at least 1.5, lines about 45 to 65 characters. A Latin word, number or @handle inside Hebrew '
        'keeps its own direction (bdi). Punctuation and quotation marks follow the Hebrew text.'),
    checklist=('No italic and no letter-spacing on Hebrew text.', 'Body line-height at least 1.4 (1.5 asked).',
               'Latin runs inside Hebrew keep their direction.'),
    measure=_measure_hebrew_typography,
)

_MOTION_PROPS = ('transition', 'transition-property', 'transition-duration', 'animation', 'animation-name', 'animation-duration')
_TIME = re.compile(r'(?<![\w.-])(-?\d*\.?\d+)(ms|s)\b')
_TIMING_WORDS = {'ease', 'linear', 'ease-in', 'ease-out', 'ease-in-out', 'step-start', 'step-end', 'infinite', 'normal', 'reverse',
                 'alternate', 'alternate-reverse', 'forwards', 'backwards', 'both', 'running', 'paused'}
_REDUCED = re.compile(r'prefers-reduced-motion\s*:\s*reduce', re.I)


def _base_css() -> str:
    """The library's base layer, which every crew page carries (section_library.BASE_CSS); '' when it cannot be read."""
    try:
        from .section_library import BASE_CSS
        return BASE_CSS
    except Exception:           # a measure never takes the build down; the missing base only means less is known
        return ''


def _no_motion(value: str) -> bool:
    """A motion declaration that moves nothing: none, a zero duration, or only zero durations."""
    v = value.strip().lower()
    if v in ('none', 'initial', 'inherit', 'unset', 'revert'):
        return True
    times = _TIME.findall(v)
    return bool(times) and all(float(n) == 0 for n, _u in times)


def _transition_parts_without_property(value: str) -> bool:
    """A transition shorthand part with no property name (only times, timing functions or var(--motion-*)) animates all."""
    for part in re.split(r',(?![^(]*\))', value):
        words = re.sub(r'var\([^)]*\)|(?:cubic-bezier|steps)\([^)]*\)|(?<![\w.-])-?\d*\.?\d+(?:ms|s)\b', ' ', part.strip().lower()).split()
        if not any(w not in _TIMING_WORDS for w in words):
            return True
    return False


_LEGACY_PSEUDO_ELEMENTS = {':before', ':after', ':first-line', ':first-letter'}
_OPENERS = {'(': ')', '[': ']'}


def _split_top(text: str, separators: str) -> list[str]:
    """`text` cut at the separator characters that are outside parentheses, square brackets and quotes (so the commas of
    `:not(.a, .b)`, the `+` of `:nth-child(2n+1)`, the `>` of `:has(> img)` and the space of `[aria-label="a b"]` stay inside)."""
    pieces, depth, quote, start = [], 0, '', 0
    for i, ch in enumerate(text):
        if quote:
            quote = '' if ch == quote else quote
        elif ch in '"\'':
            quote = ch
        elif ch in '([':
            depth += 1
        elif ch in ')]':
            depth = max(0, depth - 1)
        elif depth == 0 and ch in separators:
            pieces.append(text[start:i])
            start = i + 1
    pieces.append(text[start:])
    return [p.strip() for p in pieces if p.strip()]


def _tokens(compound: str) -> list[str]:
    """The simple selectors of one compound selector: a tag or `*`, `.class`, `#id`, `[attr]`, `:pseudo-class(args)`, `::pseudo-element`."""
    out, i, n = [], 0, len(compound)
    while i < n:
        j = i + 1
        if compound[i] in '.#:':
            while j < n and compound[j] == ':':
                j += 1
            while j < n and (compound[j].isalnum() or compound[j] in '-_\\'):
                j += 1
        elif compound[i] == '[':
            j = i
        elif compound[i] == '*':
            j = i + 1
        else:
            while j < n and (compound[j].isalnum() or compound[j] in '-_'):
                j += 1
        if compound[i] == '[' or (compound[i] == ':' and j < n and compound[j] == '('):
            # a balanced argument list or attribute block, quotes respected
            k, depth, quote = j, 0, ''
            while k < n:
                ch = compound[k]
                if quote:
                    quote = '' if ch == quote else quote
                elif ch in '"\'':
                    quote = ch
                elif ch in '([':
                    depth += 1
                elif ch in ')]':
                    depth -= 1
                    if depth == 0:
                        k += 1
                        break
                k += 1
            j = k
        out.append(compound[i:j])
        i = max(j, i + 1)
    return out


_PSEUDO_NAME = re.compile(r"""(\\.|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\[(?:"[^"]*"|'[^']*'|[^\]"'])*\])|::?[A-Za-z-][\w-]*""")


def _lower_pseudo_name(token: str) -> str:
    """A pseudo-class or pseudo-element token with every pseudo NAME in lower case, nested ones too, and the rest as written:
    `:NOT(.X:HOVER)` is `:not(.X:hover)` (the names are case-insensitive in CSS; a class name, a string and an attribute are not)."""
    if not token.startswith(':'):
        return token
    return _PSEUDO_NAME.sub(lambda m: m.group(1) or m.group(0).lower(), token)


def _simple_selectors(selector: str) -> tuple[set[str], set[str]]:
    """(the simple selectors, the pseudo-elements) of the last compound of a selector: `.card .btn.big:hover` is
    ({.btn, .big, :hover}, {}). Pseudo-classes and pseudo-elements are case-insensitive (`:AFTER` is `:after`); class names are not."""
    pieces = _split_top(selector, ' \t\n>+~')
    last = pieces[-1] if pieces else ''
    items = {_lower_pseudo_name(t) for t in _tokens(last)}
    elements = {':' + i if i in _LEGACY_PSEUDO_ELEMENTS else i for i in items if i.startswith('::') or i in _LEGACY_PSEUDO_ELEMENTS}
    return {i for i in items if not (i.startswith('::') or i in _LEGACY_PSEUDO_ELEMENTS)}, elements


# KNOWN LIMITS of the selector reader (round-2 review of #848; stated, not fixed, since the measure only informs): a backslash escape is
# not consumed (`.a\\.b` reads as `.a` and `.b`, `.md\\:x` as a pseudo-class); an escaped quote inside an attribute value ends the quote;
# tag names are compared in the case written (`BUTTON.btn` does not cover `button.btn:hover`); the NAME of a pseudo-class is lower-cased
# but its arguments are compared in the case written (`:NOT(.X)` reads as `:not(.X)`, which is not `:not(.x)`); `[data-direction="flat"i]` with no space before the flag is not read as a
# direction; `_NOT` removes one level of nesting; `.nav :is(a, button):hover` is not covered by `.nav a, .nav button`.
def _names_for(named: str, selector: str) -> bool:
    """Does a property named for `named` reach the elements `selector` styles: the same pseudo-element, and every simple selector of
    `named` also in `selector` (an element matching `.btn.big` matches `.btn`). A pseudo-element does not inherit from its
    element, and `.btn:not(.x)` names less than `.btn`. Known limit: only the last compound is read, so ancestors, specificity and
    source order are not modelled (a cascade this simple cannot be replayed from the stylesheet alone)."""
    n_rest, n_elements = _simple_selectors(named)
    s_rest, s_elements = _simple_selectors(selector)
    return n_elements == s_elements and n_rest <= s_rest


def _measure_micro_interactions(css: str, hebrew: bool) -> dict:
    """Motion the design layer adds is respectful: it needs a prefers-reduced-motion: reduce rule on the page (the library's base
    layer carries the global reset, so the page counts, not the design layer alone), and it never animates every property
    (`transition: all`, a shorthand with no property name, a duration whose selector names no property anywhere). A property is
    named by a transition shorthand or a transition-property of a selector that reaches the same elements (`_names_for`: `.btn`
    names for `.btn:hover` and `.btn.big`, not for `.btn::after` or `.btn:not(.x)`).
    A transition: none, an animation: none or a zero duration is no motion; rules inside a reduce query are the reset itself and
    are not judged. A sheet with no motion has nothing to measure."""
    rules = [r for r in _design_rules(css) if not _REDUCED.search(r['context'])]
    named: list[str] = []
    for r in rules:
        decls = {p: v.strip().lower() for p, v in r['declarations']}
        shorthand = decls.get('transition')
        names_by_shorthand = shorthand is not None and not _no_motion(shorthand) and not _transition_parts_without_property(shorthand) \
            and not re.search(r'(?:^|[\s,])all(?:[\s,]|$)', shorthand)
        prop = decls.get('transition-property')
        names_by_property = prop is not None and not _no_motion(prop) and not re.search(r'(?:^|[\s,])all(?:[\s,]|$)', prop)
        if names_by_shorthand or names_by_property:
            named += _split_top(r['selector'], ',')
    moving, bad = False, []
    for r in rules:
        where = (_split_top(r['selector'], ',') or [''])[0]
        decls = {p: v.strip().lower() for p, v in r['declarations']}
        if any(p in _MOTION_PROPS and not _no_motion(v) for p, v in decls.items()):
            moving = True
        for prop, v in decls.items():
            if prop in ('transition', 'transition-property') and not _no_motion(v):
                if re.search(r'(?:^|[\s,])all(?:[\s,]|$)', v) or (prop == 'transition' and _transition_parts_without_property(v)):
                    bad.append(f'{where}: the transition animates every property')
        duration = decls.get('transition-duration')
        if duration is not None and not _no_motion(duration) and any(not any(_names_for(n, sel) for n in named) for sel in _split_top(r['selector'], ',')):
            bad.append(f'{where}: transition-duration with no property named for this selector animates every property')
    if re.search(r'@keyframes', css):
        moving = True
    if not moving:
        return {'status': NOT_MEASURABLE, 'detail': 'the design layer adds no transition or animation'}
    if not _REDUCED.search(_base_css() + css):
        bad.append('motion with no prefers-reduced-motion: reduce rule on the page')
    if not bad:
        return {'status': MET, 'detail': 'motion names what it animates and the page switches it off under prefers-reduced-motion'}
    return {'status': NOT_MET, 'detail': '; '.join(sorted(set(bad))[:4])}


_PRIMARY = re.compile(r'var\(--color-primary(?![\w-])')
_ANY_COLOUR = re.compile(r'var\(--color-[\w-]+')
_FOCUS_SELECTOR = re.compile(r':focus(?:-visible|-within)?\b')


def _measure_color_theory(css: str, hebrew: bool) -> dict:
    """The accent is an accent: of the rules that use a colour token, at most 40 percent name --color-primary in a colour
    declaration (about the 60-30-10 habit, loosely). A rule counts as accent when any of its declarations, on any property, names
    the token outside color-mix; a tint (color-mix), a focus ring (an outline, or a :focus rule) and the --color-primary-* tokens
    do not count as the accent. Which colour is the rule's main one is not decided: a rule that mixes the accent with others
    counts once. Needs at least 8 colour rules to say anything."""
    coloured = []
    accent = 0
    for r in _design_rules(css):
        if r['context'] == 'keyframes':
            continue
        focus = bool(_FOCUS_SELECTOR.search(r['selector']))
        uses = [(p, v) for p, v in r['declarations'] if _ANY_COLOUR.search(v) and not p.startswith('outline')]
        if not uses:
            continue
        coloured.append(r)
        if focus:
            continue
        if any(_PRIMARY.search(v) and 'color-mix' not in v for _p, v in uses):
            accent += 1
    if len(coloured) < 8:
        return {'status': NOT_MEASURABLE, 'detail': f'{len(coloured)} colour rules in the design layer; fewer than 8 say nothing'}
    share = accent / len(coloured)
    if share <= 0.4:
        return {'status': MET, 'detail': f'the accent is named by {accent} of {len(coloured)} colour rules ({share:.2f})'}
    return {'status': NOT_MET, 'detail': f'the accent is named by {accent} of {len(coloured)} colour rules ({share:.2f}), over 0.40'}


_LENGTH = re.compile(r'^-?\d*\.?\d+(?:px|rem|em|%|vw|vh|ch|pt)$')
_FONT_SHORTHAND_SIZE = re.compile(r'(?:^|\s)(-?\d*\.?\d+(?:px|rem|em|%|pt))(?:\s*/\s*[\w.-]+)?(?=\s)')
_SIZE_STEPS_MAX = 8


def _sizes(value: str, token: str) -> set[str]:
    """The sizes one declaration value names: type or spacing tokens, and raw lengths (a raw size is a size too)."""
    found = {m for m in re.findall(token, value)}
    for word in re.sub(r'var\([^)]*\)|calc\([^)]*\)|clamp\([^)]*\)', ' ', value).split():
        if _LENGTH.match(word) and float(re.match(r'-?\d*\.?\d+', word).group()) != 0:
            found.add(word)
    return found


def _measure_visual_consistency(css: str, hebrew: bool) -> dict:
    """One system, not many: the design layer uses at most 8 sizes of type and 8 of spacing (padding, margin, gap), raw lengths
    counted like tokens. The limit 8 is an estimate: the library's own stylesheet uses 8 and 8; nothing calibrates it better."""
    text_steps, space_steps = set(), set()
    for r in _design_rules(css):
        for prop, value in r['declarations']:
            v = value.strip()
            if prop == 'font-size':
                text_steps |= _sizes(v, r'var\(--text-(\d+)\)')
            elif prop == 'font':
                text_steps |= {m.group(1) for m in _FONT_SHORTHAND_SIZE.finditer(' ' + v + ' ')}
                text_steps |= set(re.findall(r'var\(--text-(\d+)\)', v))
            elif prop.startswith(('padding', 'margin', 'gap', 'row-gap', 'column-gap')):
                space_steps |= _sizes(v, r'var\(--space-(\d+)\)')
    if not text_steps and not space_steps:
        return {'status': NOT_MEASURABLE, 'detail': 'the design layer sets no type or spacing size'}
    bad = []
    if len(text_steps) > _SIZE_STEPS_MAX:
        bad.append(f'{len(text_steps)} type sizes')
    if len(space_steps) > _SIZE_STEPS_MAX:
        bad.append(f'{len(space_steps)} spacing sizes')
    if not bad:
        return {'status': MET, 'detail': f'{len(text_steps)} type sizes and {len(space_steps)} spacing sizes'}
    return {'status': NOT_MET, 'detail': f'the design layer uses ' + ' and '.join(bad) + f' (at most {_SIZE_STEPS_MAX} of each)'}


MICRO_INTERACTIONS = Skill(
    key='skill.micro_interactions', version='1',
    purpose='Controls answer a touch or a hover in a way a person feels, and never against their settings.',
    boundaries='Motion of controls and sections only; never hides or moves a fact.',
    roles=(ROLE_PAGE_DEVELOPER, ROLE_PAGE_REVIEWER), kinds=('frame', 'contact', 'review'),
    guidance=(
        'Micro interactions. Give every button, link and field a visible state change on hover, focus-visible and press, '
        'using only the motion tokens (var(--motion-fast) for state changes). Name the property you animate (colour, '
        'transform, opacity), never `transition: all`. Put every transition and animation behind a prefers-reduced-motion '
        'rule that switches it off.'),
    checklist=('Every control changes on hover and focus-visible.', 'No transition: all.', 'prefers-reduced-motion switches motion off.'),
    measure=_measure_micro_interactions,
)

COLOR_THEORY = Skill(
    key='skill.color_theory', version='1',
    purpose='The palette is used the way a colourist would: a calm base, one accent that means something.',
    boundaries='Use of the palette only; never a colour outside the brief\'s tokens.',
    roles=(ROLE_PAGE_DEVELOPER, ROLE_PAGE_REVIEWER), kinds=('opening', 'offer', 'proof', 'review'),
    guidance=(
        'Color theory. Let the background and ink tokens carry most of the page, the surface and border tokens give '
        'structure, and keep the primary (the accent) for what the visitor should act on or remember: the one filled button, '
        'a rule, a number. If most rules use the accent it stops being one. Never pair two tones of similar lightness for text '
        'and its background.'),
    checklist=('The accent is on a small share of the colour rules.', 'Base tokens carry most of the page.'),
    measure=_measure_color_theory,
)

VISUAL_CONSISTENCY = Skill(
    key='skill.visual_consistency', version='1',
    purpose='The page reads as one system: the same few sizes and spaces everywhere.',
    boundaries='Sizes and spacing of the design layer only.',
    roles=(ROLE_PAGE_DEVELOPER, ROLE_PAGE_REVIEWER), kinds=('frame', 'opening', 'offer', 'proof', 'contact', 'review'),
    guidance=(
        'Visual consistency. Use few steps of the type scale (at most eight across the page) and few of the spacing scale '
        '(at most eight): the same step for the same job in every section, the same padding on every card and button of one '
        'kind, one radius. A new size needs a reason; when two sections do the same job they look the same.'),
    checklist=('At most 8 type sizes and 8 spacing sizes in the design layer.', 'The same job gets the same step everywhere.'),
    measure=_measure_visual_consistency,
)

CREW_SKILLS: tuple[Skill, ...] = (VISUAL_HIERARCHY, HEBREW_TYPOGRAPHY, MICRO_INTERACTIONS, COLOR_THEORY, VISUAL_CONSISTENCY)


def crew_guidance(role: str, kind: str) -> tuple[str, list[dict]]:
    """(the guidance text for one crew call, the skills it loads): what the build's evidence records as loaded."""
    chosen = skills_for(role, CREW_SKILLS, kind)
    return guidance_for_kind(role, kind, CREW_SKILLS), [s.ref() for s in chosen]


def measure_crew(css: str, pages: dict[str, str]) -> list[dict]:
    """Every crew skill that measures the stylesheet, on this page: [{key, version, status, detail, group?, change?}]."""
    hebrew = any(_HEBREW_LETTER.search(html) for html in pages.values())
    out = []
    for s in CREW_SKILLS:
        if s.measure is not None:
            try:
                out.append({**s.ref(), **s.measure(css, hebrew)})
            except Exception as exc:          # a measure that crashed is said, never a pass and never a crash of the build
                out.append({**s.ref(), 'status': NOT_RUN, 'detail': f'{type(exc).__name__}: {exc}'[:300]})
    return out


# Checks that judge a page. With no page they return [] without having looked at anything, which is not a pass.
_PAGE_CHECKS = (_styled_page, _rtl_for_hebrew, _time_ranges_isolated, _placeholder_copy, _invented_contact,
                _images_without_alt, _unlabelled_inputs)


# Of those, the ones that skip a file without <html: a template fragment is no page to them, so it is not a look either.
_DOCUMENT_CHECKS = (_styled_page, _rtl_for_hebrew, _time_ranges_isolated)


def _has_page(check, repository: dict, context: dict) -> bool:
    """Is there anything this check would look at?"""
    return any('<html' in text.lower() or (check not in _DOCUMENT_CHECKS
                                           and re.search(r'<(?:body|main|div|section|form|input|img|p|h1)\b', text, re.I))
               for text in _pages(repository, context).values())


def checklist_for_review() -> list[dict]:
    return [{'skill': s.key, 'checks': list(s.checklist)} for s in skills_for(ROLE_REVIEWER)]


def static_findings(repository: dict, context: dict | None = None, *,
                    evidence: list[dict] | None = None) -> list[StaticFinding]:
    """Run the existing probes once. Optional evidence records completed checks,
    not configured guidance or overall product verification. Exceptions keep
    their original behavior; an interrupted check is never marked complete.
    """
    context = context or {}
    out: list[StaticFinding] = []
    import dataclasses
    for skill in WEB_SKILLS:
        checks = []
        for check in skill.static_checks:
            found = [dataclasses.replace(f, probe=check.__name__) for f in check(repository, context)]
            out.extend(found)
            if evidence is not None:
                looked = bool(found) or check not in _PAGE_CHECKS or _has_page(check, repository, context)
                checks.append({'probe': check.__name__,
                               'status': 'FINDINGS' if found else 'NO_FINDINGS' if looked else 'NOT_JUDGED',
                               'findings': len(found),
                               'blocking': sum(f.severity == 'blocking' for f in found)})
        if skill.owner_checks and context.get('skill_checks'):
            found, records = _checks.run(skill, repository, context)
            out.extend(found)
            if any(r['status'] in ('FINDINGS', 'NO_FINDINGS') for r in records):
                checks.extend(records)
            elif evidence is not None:              # nothing was judged: the reasons are kept and the skill is not called executed
                evidence.append({**skill.ref(), 'status': 'NO_STATIC_CHECKS', 'checks': records})
                continue
        if evidence is not None and skill.static_checks and all(c['status'] == 'NOT_JUDGED' for c in checks):
            evidence.append({**skill.ref(), 'status': 'NO_STATIC_CHECKS', 'checks': checks})   # no page to look at: nothing ran
            continue
        if evidence is not None:
            evidence.append({**skill.ref(), 'status': 'STATIC_CHECKS_COMPLETED' if checks else 'NO_STATIC_CHECKS',
                             'checks': checks})
    return out


def registered_skills() -> list[dict]:
    """Every skill whose guidance exists. It says nothing about a run: see applied_skills."""
    return [s.ref() for s in WEB_SKILLS]


def applied_skills(execution: list[dict]) -> list[dict]:
    """The skills one review round ran (law 4): the round's own `skill_execution` records whose checks completed."""
    from .skill_effect import completed
    return [{'key': r['key'], 'version': r['version']} for r in execution if completed(r)]
