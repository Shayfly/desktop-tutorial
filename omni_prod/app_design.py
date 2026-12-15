"""APP_DESIGN: the design-and-code contract of a generated WEB APP, checked by a tool and not asked for in a prompt
(the owner, 2026-12-12: "אנחנו לא מייצרים תוצאות גנריות ... סקילים וכלים לדעת לייצר כל הכול ברמה הכי גבוהה").

What the audit (docs/work/web-app-quality-audit.md) found: every instruction about the look and the structure of an app
(skills_runtime.VISUAL_DESIGN, CODE_STRUCTURE, the architect's "avoid generic AI-template styling") is a sentence to the
model; the only tool that checks the look is `_styled_page`, which a page passes with 40 CSS declarations, one custom
property and one @media rule, and the only business-page minimum (skill_units.design_minimum) says outright that an app
screen is not judged. This gate is the missing check. Static, deterministic, no model, bounded (MAX_SCAN_CHARS per
file, MAX_FINDINGS kept). It reads the page the product serves (skill_units.gate.served_copy, as APP_STATES does), with
the stylesheets the repository carries, and the repository's source files.

Page, per page that has a form, a table, a button or a field (an app screen):
  APPD_TOKENS_DECORATIVE   custom properties are declared on :root but the rules use hard-coded colours more often than
                           var(--...): the design system exists on paper only (a page with no tokens at all is
                           `_styled_page`'s finding, not repeated here)
  APPD_NO_CONTROL_STATES   the page has a button and the CSS styles no :hover, or no :disabled / [disabled]
  APPD_MOTION_UNGUARDED    a transition or an animation, and no `prefers-reduced-motion` rule (WCAG 2.3.3)
  APPD_TABLE_NOT_SCROLLABLE  a <table> and no overflow-x:auto|scroll (or overflow:auto|scroll) anywhere: on a phone the
                           table pushes the whole page sideways (the exact measurement is G-APPLE's render step)
  APPD_NO_MAIN_LANDMARK    the page has no <main> (and no role="main")
  APPD_FIELD_TYPE          an e-mail or phone field that is a plain text input: no right keyboard, no autofill
Repository, every source file that is not a test:
  APPD_FILE_TOO_LARGE      more than MAX_FILE_LINES lines or MAX_FILE_CHARS characters (skill.code_structure says "no
                           file over about 600 lines or 25,000 characters"; nothing checked it, and bld_624610bc wrote
                           a 51,000-character app.py)

Not seen, said here and not hidden: a page built by a script after load (an input or a table written by JavaScript is
not in the markup this reads); colour contrast (skill_units.a11y_contrast); measured layout (omni_prod/g_apple.render).

The flag OMNI_WEBAPP_QUALITY = off | owner | all (default off; any other value raises, CLAUDE.md section 3) decides whether
a build is checked and whether the generator is told the contract. Off: nothing is installed, the spec and the evidence are
byte for byte what they were. The gate itself is CALIBRATING (skill_units.gate): it warns, it does not block, until three
builds have shown its findings are right.
"""
from __future__ import annotations

import logging
import re
from dataclasses import replace

GATE = 'APP_DESIGN'
ACCEPTANCE_PREFIX = 'gate-APP_DESIGN-'
REQUIREMENT = 'APP-DESIGN'
CODES = ('APPD_TOKENS_DECORATIVE', 'APPD_NO_CONTROL_STATES', 'APPD_MOTION_UNGUARDED', 'APPD_TABLE_NOT_SCROLLABLE',
         'APPD_NO_MAIN_LANDMARK', 'APPD_FIELD_TYPE', 'APPD_FILE_TOO_LARGE')
MAX_FILE_LINES = 600
MAX_FILE_CHARS = 25_000
MAX_SCAN_CHARS = 400_000
MAX_FINDINGS = 40
MIN_LITERALS = 9              # fewer hard-coded colours than this outside :root is never "decorative tokens"
_LOG = logging.getLogger(__name__)

RULE = ('Web app design contract (checked by a tool after the build). Declare the colours, spacing and radii once as custom '
        'properties on :root and use var(--...) in every rule: a hard-coded hex or rgb() colour outside :root is a defect. '
        'Style buttons for :hover, :focus-visible and :disabled. Wrap every <table> in a container with overflow-x:auto so a '
        'phone scrolls the table, not the page. Put the screen inside <main>. Give every transition and animation a '
        '@media (prefers-reduced-motion: reduce) rule that turns it off. An e-mail field is type="email" with '
        'autocomplete="email", a phone field is type="tel" with autocomplete="tel". Keep every source file under 600 lines '
        'and 25,000 characters: split by responsibility (app.py routing, db.py, rules.py, static/ for the page).')

_FIX = {
    'APPD_TOKENS_DECORATIVE': 'Replace the hard-coded colours in the rules with var(--token) and add the missing tokens to :root.',
    'APPD_NO_CONTROL_STATES': 'Style button:hover, button:focus-visible and button:disabled (a disabled button looks disabled).',
    'APPD_MOTION_UNGUARDED': 'Add @media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important } }.',
    'APPD_TABLE_NOT_SCROLLABLE': 'Wrap each <table> in <div class="table-wrap"> and give .table-wrap { overflow-x: auto }.',
    'APPD_NO_MAIN_LANDMARK': 'Wrap the screen content in <main> so a screen reader can jump to it.',
    'APPD_FIELD_TYPE': 'Use type="email" (autocomplete="email") or type="tel" (autocomplete="tel", inputmode="tel") for the field.',
    'APPD_FILE_TOO_LARGE': f'Split the file by responsibility so every file stays under {MAX_FILE_LINES} lines and {MAX_FILE_CHARS} characters.',
}

_BRACE = re.compile(r'[{}]')
_STYLE_OPEN = re.compile(r'<style\b', re.I)
_STYLE_CLOSE = re.compile(r'</style\s*>', re.I)
MAX_TAG_CHARS = 2000      # an <input ...> longer than this is not read: the scan of one tag is bounded (a repeated unclosed tag was quadratic)
_LITERAL = re.compile(r'#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(', re.I)
_SEP = r'(?:\s*,\s*|[^\S ]*\ \s*)'   # = \s*[, ]\s* with one way to split a run of spaces (the old form was quadratic on 'rgb(0' + many spaces)
_NEUTRAL = re.compile(r'#(?:fff|ffffff|000|000000)\b|\brgba?\(\s*(?:0%s0%s0|255%s255%s255)' % ((_SEP,) * 4), re.I)
_INTERACTIVE = re.compile(r'<(?:form|table|button|input|select|textarea)\b', re.I)
_BUTTON = re.compile(r'<button\b|<input\b[^>]{0,%d}\btype\s*=\s*["\']?(?:submit|button)\b' % MAX_TAG_CHARS, re.I)
_INPUT = re.compile(r'<input\b([^>]{0,%d})>' % MAX_TAG_CHARS, re.I | re.S)
_INPUT_OPEN = re.compile(r'<input\b', re.I)
_ATTR = re.compile(r'([\w:-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))')
_EMAILISH = re.compile(r'e-?mail|מייל|אימייל|דוא"?ל', re.I)
_PHONEISH = re.compile(r'phone|\btel\b|mobile|טלפון|נייד|סלולר', re.I)
_SOURCE_EXT = ('.py', '.js', '.mjs', '.css', '.html', '.htm')
_VENDORED = re.compile(r'(?:^|/)(?:node_modules|vendor|vendors|third_party|dist|build)/|\.min\.(?:js|css)$', re.I)


def _finding(code: str, where: str, why: str) -> dict:
    if code not in CODES:
        raise ValueError(f'unknown APP_DESIGN code {code!r}')
    return {'code': code, 'where': where, 'why': why, 'fix': _FIX[code]}


def _style_blocks(html: str) -> list[str]:
    """The text of every <style ...>...</style> block, in one pass (what findall of <style\\b[^>]*>(.*?)</style\\s*> returned; that
    regex was quadratic on a repeated unclosed <style>). Once an opening tag has no '>' or no closing tag after it, no later one has."""
    out, pos = [], 0
    while True:
        opened = _STYLE_OPEN.search(html, pos)
        if not opened:
            break
        gt = html.find('>', opened.end())
        if gt < 0:
            break
        closed = _STYLE_CLOSE.search(html, gt + 1)
        if not closed:
            break
        out.append(html[gt + 1:closed.start()])
        pos = closed.end()
    return out


def _strip_comments(css: str) -> str:
    """css without its /* ... */ comments, in one pass. An unterminated /* is left as it is (what the regex /\\*.*?\\*/ did)."""
    out, pos = [], 0
    while True:
        start = css.find('/*', pos)
        if start < 0:
            break
        end = css.find('*/', start + 2)
        if end < 0:
            break
        out.append(css[pos:start])
        pos = end + 2
    out.append(css[pos:])
    return ''.join(out)


def _blocks(css: str) -> list[tuple[str, str]]:
    """(selector, body) of every innermost block `text { text }`, in one pass over the braces (linear in the length of css).
    The same blocks as findall of ([^{}]*)\\{([^{}]*)\\}, which is quadratic on a long stretch without a brace."""
    braces = [m.start() for m in _BRACE.finditer(css)]
    out: list[tuple[str, str]] = []
    pos = i = 0
    while i < len(braces):
        b = braces[i]
        if css[b] == '{' and i + 1 < len(braces) and css[braces[i + 1]] == '}':
            out.append((css[pos:b], css[b + 1:braces[i + 1]]))
            pos = braces[i + 1] + 1
            i += 2
        else:
            pos = b + 1
            i += 1
    return out


def _rules(css: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """(selector, [(property, value)]) of every innermost rule block; comments removed first."""
    out = []
    for sel, body in _blocks(_strip_comments(css)):
        decls = []
        for part in body.split(';'):
            if ':' in part:
                prop, _, value = part.partition(':')
                decls.append((prop.strip().lower(), value.strip()))
        out.append((sel.strip(), decls))
    return out


def _is_root(selector: str) -> bool:
    s = selector.lower()
    return ':root' in s or '[data-theme' in s or s.startswith('html[')


def css_findings(css: str, markup: str, where: str) -> list[dict]:
    """The stylesheet checks of one page (its own <style> blocks and the repository's stylesheets, joined)."""
    rules = _rules(css)
    plain = _strip_comments(css)
    out: list[dict] = []
    tokens = sum(1 for sel, decls in rules if _is_root(sel) for prop, _ in decls if prop.startswith('--'))
    var_uses = literals = 0
    for sel, decls in rules:
        if _is_root(sel):
            continue
        for prop, value in decls:
            var_uses += value.count('var(--')
            literals += len(_LITERAL.findall(_NEUTRAL.sub('', value)))
    if tokens and literals >= MIN_LITERALS and literals > var_uses:
        out.append(_finding('APPD_TOKENS_DECORATIVE', where,
                            f'{tokens} tokens declared on :root, but the rules hold {literals} hard-coded colours against '
                            f'{var_uses} var(--...) uses'))
    if _BUTTON.search(markup):
        missing = [name for name, pat in ((':hover rule', r':hover\b'), (':disabled or [disabled] rule', r':disabled\b|\[disabled\]'))
                   if not re.search(pat, plain)]
        if missing:
            out.append(_finding('APPD_NO_CONTROL_STATES', where, 'the page has a button and the CSS has no ' + ' and no '.join(missing)))
    moving = any(prop.startswith(('transition', 'animation')) and value.lower() not in ('none', '0', '0s', '0ms')
                 for _, decls in rules for prop, value in decls) or '@keyframes' in plain
    if moving and 'prefers-reduced-motion' not in plain:
        out.append(_finding('APPD_MOTION_UNGUARDED', where, 'the CSS has a transition or an animation and no prefers-reduced-motion rule'))
    if re.search(r'<table\b', markup, re.I) and not any(
            prop in ('overflow-x', 'overflow') and value.split()[0:1] and value.split()[0].lower() in ('auto', 'scroll')
            for _, decls in rules for prop, value in decls) and not re.search(r'style\s*=\s*"[^"]*overflow(?:-x)?\s*:\s*(?:auto|scroll)', markup, re.I):
        out.append(_finding('APPD_TABLE_NOT_SCROLLABLE', where, 'a <table> and no overflow-x:auto|scroll rule anywhere'))
    return out


def markup_findings(markup: str, where: str) -> list[dict]:
    out: list[dict] = []
    if re.search(r'<body\b', markup, re.I) and not re.search(r'<main\b|\brole\s*=\s*["\']main["\']', markup, re.I):
        out.append(_finding('APPD_NO_MAIN_LANDMARK', where, 'no <main> element'))
    read = 0
    for m in _INPUT.finditer(markup):
        read += 1
        attrs = {k.lower(): (a or b or c) for k, a, b, c in _ATTR.findall(m.group(1))}
        kind = (attrs.get('type') or 'text').lower()
        label = ' '.join(attrs.get(k, '') for k in ('name', 'id', 'placeholder', 'aria-label', 'autocomplete'))
        name = attrs.get('name') or attrs.get('id') or '(unnamed)'
        if kind in ('text', 'search') and _EMAILISH.search(label):
            out.append(_finding('APPD_FIELD_TYPE', f'{where} <input {name}>', f'an e-mail field is type="{kind}"'))
        elif kind in ('text', 'search', 'number') and _PHONEISH.search(label):
            out.append(_finding('APPD_FIELD_TYPE', f'{where} <input {name}>', f'a phone field is type="{kind}"'))
    unread = len(_INPUT_OPEN.findall(markup)) - read
    if unread:
        _LOG.warning('APP_DESIGN_INPUT_NOT_READ where=%s count=%s: an <input> with no ">" within %s characters is not checked', where, unread, MAX_TAG_CHARS)
    return out


def file_findings(repository: dict) -> list[dict]:
    from .repair_contracts import _TEST_FILE
    out = []
    for path, text in sorted(repository.items()):
        if (not isinstance(text, str) or not path.lower().endswith(_SOURCE_EXT) or _TEST_FILE.search(path)
                or _VENDORED.search(path)):
            continue
        lines = text.count('\n') + (1 if text and not text.endswith('\n') else 0)
        if lines > MAX_FILE_LINES or len(text) > MAX_FILE_CHARS:
            out.append(_finding('APPD_FILE_TOO_LARGE', path, f'{lines} lines, {len(text)} characters '
                                f'(the limit is {MAX_FILE_LINES} lines and {MAX_FILE_CHARS} characters)'))
    return out


def check(repository: dict, rendered=None) -> dict:
    """{'status': 'pass'|'fail'|'NOT_RUN', 'screens': n, 'findings': [...]} for one generated repository.
    `rendered`: the preview smoke's {'/': html} of this round, when it passed (skill_units.gate.served_copy)."""
    from .repair_contracts import _TEST_FILE
    from .skill_units.gate import pages, served_copy
    sources = {p: t for p, t in repository.items() if isinstance(t, str) and p.lower().endswith(_SOURCE_EXT)
               and not _TEST_FILE.search(p)}
    if not sources:
        return {'status': 'NOT_RUN', 'reason': 'no source file in the generated repository', 'screens': 0, 'findings': []}
    sheets = ' '.join(t[:MAX_SCAN_CHARS] for p, t in sorted(sources.items()) if p.lower().endswith('.css'))
    findings: list[dict] = []
    screens = 0
    for path, html in served_copy(pages(repository), rendered):
        html = html[:MAX_SCAN_CHARS]
        if not _INTERACTIVE.search(html):
            continue                                     # a page with nothing to operate is not an app screen
        screens += 1
        css = ' '.join(_style_blocks(html)) + ' ' + sheets
        findings += markup_findings(html, path) + css_findings(css, html, path)
    findings += file_findings(repository)
    seen: set[tuple] = set()
    unique = []
    for f in findings:
        key = (f['code'], f['where'])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    kept = unique[:MAX_FINDINGS]
    return {'status': 'fail' if kept else 'pass', 'screens': screens, 'findings': kept,
            'findings_omitted': len(unique) - len(kept)}


class AppDesignExecutor:
    """warn: findings are recorded (last_check, the log, the build evidence) and the build goes on. block: every code
    found fails the round, one acceptance failure per code, written for the repair model."""

    def __init__(self, inner, mode: str):
        self._inner, self.mode, self.last_check = inner, mode, None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from .autonomous_core import AcceptanceFailure
        report = self._inner.execute(repository=repository, spec=spec)
        rendered = getattr(self._inner, 'last_pages', None) if report.passed else None
        result = check(repository, rendered if isinstance(rendered, dict) else None)
        self.last_check = {**result, 'mode': self.mode}
        if result['status'] == 'NOT_RUN':
            _LOG.warning('GATE_NOT_RUN gate=%s %s', GATE, result['reason'])
            return report
        _LOG.info('APP_DESIGN mode=%s status=%s screens=%s findings=%s', self.mode, result['status'], result['screens'],
                  [(f['code'], f['where']) for f in result['findings']][:12])
        if result['status'] == 'pass' or self.mode != 'block':
            return report
        by_code: dict[str, list[dict]] = {}
        for f in result['findings']:
            by_code.setdefault(f['code'], []).append(f)
        problems = tuple(AcceptanceFailure(
            ACCEPTANCE_PREFIX + code,
            f"{code}: {'; '.join(f['why'] for f in fs[:3])}{f' (and {len(fs) - 3} more)' if len(fs) > 3 else ''}. {_FIX[code]}")
            for code, fs in by_code.items())
        return replace(report, passed=False, failures=tuple(report.failures) + problems)


def install(engine, *, prompt: str, account_id=None, is_game: bool = False) -> str:
    """Install APP_DESIGN on an app build the flag lets through. Returns 'flag_off' (nothing touched: the build is byte for
    byte what it was), 'not_applicable' (a content-only site, a game), or the gate mode."""
    from .feature_flags import webapp_quality
    from .skill_units import gate as G
    from .app_states import applies
    core = getattr(engine, 'core', engine)
    if not webapp_quality(account_id):                     # an unknown OMNI_WEBAPP_QUALITY raises on every build
        return 'flag_off'
    mode = G.mode(GATE)                                    # an unknown OMNI_GATE_APP_DESIGN raises too
    ok, why = applies(prompt)
    if is_game:
        ok, why = False, 'game'
    core.app_design_decision = {'applies': ok, 'why': why}
    if not ok:
        _LOG.info('GATE_NOT_APPLICABLE gate=%s reason=%s', GATE, why)
        return 'not_applicable'
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = mode
    core.gate_modes = modes
    if mode == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this app build is NOT checked by %s', GATE, GATE, GATE)
        return mode
    _LOG.info('GATE_ON gate=%s mode=%s reason=%s', GATE, mode, why)
    core.executor = core.app_design_check = AppDesignExecutor(core.executor, mode)
    return mode


def with_rule(spec):
    """The spec with the APP-DESIGN requirement in it, added once. Deterministic, no model."""
    from .product_spec import ProductSpec
    data = spec.to_dict()
    if any(r['id'] == REQUIREMENT for r in data['requirements']):
        return spec
    data['requirements'].append({'id': REQUIREMENT, 'text': RULE, 'kind': 'quality', 'mandatory': False})
    return ProductSpec.from_dict(data)


class AppDesignArchitect:
    """Wraps the engine's architect: every spec of a checked app build tells the generator the contract before it writes."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        return with_rule(self._inner.create_spec(prompt, *args, **kwargs))


def carry_rule(engine) -> bool:
    """On an installed build, give the generator the rule through the spec. False (and said) otherwise."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'app_design_decision', None)
    if not (isinstance(decision, dict) and decision.get('applies')) or not isinstance(
            getattr(core, 'app_design_check', None), AppDesignExecutor):
        core.app_design_rule_carried = False
        return False
    carried = False
    for holder in (core, engine):
        architect = getattr(holder, 'architect', None)
        if architect is not None and not isinstance(architect, AppDesignArchitect):
            holder.architect = AppDesignArchitect(architect)
        carried = carried or isinstance(getattr(holder, 'architect', None), AppDesignArchitect)
    core.app_design_rule_carried = carried
    if not carried:
        _LOG.warning('APP_DESIGN_RULE_NOT_CARRIED: the engine has no architect; the generator is not told the contract')
    return carried


def report(engine) -> dict | None:
    """For the build evidence ('app_design'): None when the flag kept the gate off (the evidence is then unchanged)."""
    core = getattr(engine, 'core', engine)
    decision = getattr(core, 'app_design_decision', None)
    if not isinstance(decision, dict):
        return None
    modes = getattr(core, 'gate_modes', None)
    checker = getattr(core, 'app_design_check', None)
    carried = getattr(core, 'app_design_rule_carried', None)
    return {'gate': GATE, 'applies': decision.get('applies'), 'why': decision.get('why'),
            'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'rule_carried': carried if isinstance(carried, bool) else None,
            'last': checker.last_check if isinstance(checker, AppDesignExecutor) else None}
