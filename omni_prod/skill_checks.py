"""Real checks for skills that were prompt text only (docs/design/agents-skills-single-source.md, section 3).

13 of the 20 WEB_SKILLS had no executable check: nothing looked at the built product to see whether the text was followed.
This module holds the checks of the first three, `ui_states`, `error_resilience` and `request_fidelity`. It is not a registry:
each check hangs on its own Skill (`skills_runtime.Skill.owner_checks`), is declared next to every other probe
(`probe_manifest.SKILL_CHECK_PROBES`), runs inside `skills_runtime.static_findings`, and its findings take the path every
static finding takes (product_review -> REVIEW failure -> repair). No model, no network, nothing written.

OMNI_SKILL_CHECKS = off | report | repair, default off, the owner's account only (pricing.owner_account). Any other value raises.
  off      nothing here runs; findings and evidence are what they were
  report   every check runs; every finding is advisory: it is in the build evidence and no repair is asked for
  repair   (acts as `report` today: no check is declared `repairs: True`) a finding of a check declared so blocks the round and goes to the repair with its file and line; a
           check declared `repairs: False` stays report-only, for the reason written beside it in the manifest
In one thing they differ today: only `repair` tells the code writer (codegen_tools `run`) what the checks found, and never
what request_fidelity found. In `report` the writer's prompts are those of `off`; the findings are only recorded.

A check that cannot judge a product raises NotJudged(reason). It is recorded NOT_JUDGED with the reason, never as a pass, and a
skill whose checks all ended so stays GUIDANCE_ONLY in skill_effect. A check that reads the scan of a gate installed in the same
build (`same_as_gate`: APP_STATES) is recorded REPORTED_BY_GATE when that gate reports or repairs the finding itself. A check that crashes is recorded NOT_RUN with the error.
What is looked for is written narrowly on purpose: where the code cannot be followed (an element reached through an object, a
handler in a framework), the check says nothing rather than guess.
"""
from __future__ import annotations

import ast
import logging
import os
import re

from .secret_redaction import redact as redact_secrets     # before every cut: a cut key is no longer recognised

MODES = ('off', 'report', 'repair')
NOT_JUDGED, NOT_RUN, REPORTED_BY_GATE = 'NOT_JUDGED', 'NOT_RUN', 'REPORTED_BY_GATE'
MAX_FINDINGS_PER_CHECK = 6
MAX_CALL_DEPTH = 4
_LOG = logging.getLogger(__name__)


class NotJudged(Exception):
    """This product, or this request, gives the check nothing it can decide on. The message is the reason."""


def mode(account_id=None) -> str:
    """The mode for this account. The value is validated for every account, so a typing mistake is never read as off."""
    raw = (os.getenv('OMNI_SKILL_CHECKS') or 'off').strip().lower()
    if raw not in MODES:
        raise ValueError(f'OMNI_SKILL_CHECKS must be one of {list(MODES)}, not {raw!r}')
    from .pricing import owner_account
    return raw if raw != 'off' and owner_account(account_id) else 'off'


def install(engine, account_id=None) -> str:
    """Tell the build's review which mode to run in. Returns the mode; 'off' leaves the review untouched."""
    value = mode(account_id)
    if value == 'off':
        return value
    from .behavior_acceptance import find_in_chain
    from .product_review import ProductReviewExecutor
    review = find_in_chain(getattr(engine, 'executor', None), ProductReviewExecutor)
    if review is None:
        _LOG.warning('SKILL_CHECKS_NOT_INSTALLED mode=%s: this engine has no product review', value)
        return 'not_installed'
    review.skill_checks = value
    core = getattr(engine, 'core', engine)
    review.gate_modes = lambda: dict(getattr(core, 'gate_modes', None) or {})     # read in the round: gates are installed later
    _LOG.info('SKILL_CHECKS_ON mode=%s', value)
    return value


def run(skill, repository: dict, context: dict) -> tuple[list, list[dict]]:
    """(findings, evidence records) of one skill's owner checks, severity already set by the mode and the manifest."""
    import dataclasses
    from .probe_manifest import SKILL_CHECK_PROBES
    value = context.get('skill_checks')
    if value not in ('report', 'repair'):
        raise ValueError(f'skill checks run only in report or repair, not {value!r}')
    findings, records = [], []
    for check in skill.owner_checks:
        name = check.__name__
        declared = SKILL_CHECK_PROBES[name]
        severity = 'blocking' if value == 'repair' and declared['repairs'] else 'advisory'
        gate = declared.get('same_as_gate')
        gate_mode = (context.get('gate_modes') or {}).get(gate, 'off') if gate else 'off'
        if gate_mode == 'block' or (gate_mode == 'warn' and severity == 'advisory'):
            # the same scan already reports these findings in this build: one finding, one report. A gate that only warns asks
            # for no repair, so in `repair` a check that repairs still speaks.
            records.append({'probe': name, 'status': REPORTED_BY_GATE, 'reason': f'gate {gate} ({gate_mode}) reports the same scan',
                            'findings': 0, 'blocking': 0})
            continue
        try:
            found = check(repository, context)
        except NotJudged as why:
            records.append({'probe': name, 'status': NOT_JUDGED, 'reason': str(why)[:300], 'findings': 0, 'blocking': 0})
            continue
        except Exception as exc:                   # said, never a pass, and never the end of the customer's build
            _LOG.exception('skill check %s crashed', name)
            records.append({'probe': name, 'status': NOT_RUN, 'reason': f'{type(exc).__name__}: {exc}'[:300],
                            'findings': 0, 'blocking': 0})
            continue
        kept = [dataclasses.replace(f, severity=severity, probe=name, anchor=_code_at(repository, f.file) or f.anchor)
                for f in found[:MAX_FINDINGS_PER_CHECK]]
        findings += kept
        records.append({'probe': name, 'status': 'FINDINGS' if found else 'NO_FINDINGS', 'findings': len(found),
                        'blocking': len(kept) if severity == 'blocking' else 0})
    return findings, records


def _code_at(repository: dict, where: str) -> str:
    """The anchor of a finding: the named line with three lines on each side. While the repair changes the code there the
    anchor changes too, so the quarantine (product_review._quarantine) releases only a finding nobody is working on."""
    from .skills_runtime import _anchor
    path, _, line = where.rpartition(':')
    if not line.isdigit() or not isinstance(repository.get(path), str):
        return ''
    at = int(line)
    return _anchor('\n'.join(repository[path].split('\n')[max(0, at - 4):at + 3]))


# ------------------------------------------------------------------------------------------------- what the checks read

def _product(repository: dict) -> dict[str, str]:
    """The product's own text files: a test file is never served and never judged."""
    from .repair_contracts import _TEST_FILE
    return {p: t for p, t in repository.items() if isinstance(t, str) and not _TEST_FILE.search(p)}


def _finding(skill: str, where: str, problem: str, fix: str, anchor: str = ''):
    from .skills_runtime import StaticFinding, _anchor
    return StaticFinding(skill, 'advisory', where, problem, fix, anchor=_anchor(anchor or problem))


_WHERE = re.compile(r'^(?P<path>[^#\n]+?)(?:#(?P<doc>\d+))?(?: \(script at line \d+\))?(?::(?P<line>\d+))?$')


def _located(product: dict, where: str) -> str:
    """app_states names a line inside a page; a page kept in a Python string starts further down. This is the line in the
    file itself, which is what a repair opens. A place it cannot read is returned as it was given."""
    m = _WHERE.match(where)
    if not m or m['path'] not in product:
        return where
    line = int(m['line']) if m['line'] else None
    if m['doc'] is None:
        return where if line is None else f"{m['path']}:{line}"
    from .skill_units.gate import _DOC
    docs = list(_DOC.finditer(product[m['path']]))
    if not 1 <= int(m['doc']) <= len(docs):
        return where
    start = product[m['path']].count('\n', 0, docs[int(m['doc']) - 1].start())
    return f"{m['path']}:{start + (line or 1)}"


def _page_scripts(product: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(page, [(where, script text)])] of every page, and one more entry for script files no page loads by name."""
    from .app_states import page_parts
    from .skill_units.gate import pages
    out, loaded = [], set()
    for path, html in pages(product):
        _, scripts, used, _ = page_parts(path, html, product)
        loaded.update(used)
        out.append((path, scripts))
    orphans = [(p, t) for p, t in sorted(product.items()) if p.endswith(('.js', '.mjs')) and p not in loaded]
    if orphans:
        out.append(('(scripts no page names)', orphans))
    return [(name, scripts) for name, scripts in out if scripts]


def _app_states(product: dict, context: dict) -> dict:
    """The one scan of screens and server errors (omni_prod/app_states), once for all the checks of a review round."""
    if '_app_states' not in context:
        from . import app_states
        context['_app_states'] = app_states.check(product)
    return context['_app_states']


def _from_app_states(skill: str, codes: tuple, product: dict, context: dict) -> list:
    return [_finding(skill, _located(product, f['where']), f"{f['code']}: {f['why']}", f['fix'], f['code'] + f['where'])
            for f in _app_states(product, context)['findings'] if f['code'] in codes]


# ------------------------------------------------------------------------------------------------------ skill.ui_states

_LOOKUP = re.compile(r'(?:document\s*\.\s*)?(getElementById|querySelector|\$)\s*\(\s*([\'"`])([^\'"`$]+)\2\s*\)')
_RECEIVER = r'(?<![\w$.])(?P<recv>(?:(?:document\s*\.\s*)?(?:getElementById|querySelector|\$)\s*\(\s*[\'"`][^\'"`]*[\'"`]\s*\)|[\w$]+(?:\s*\??\.\s*[\w$]+)*?))'
_HIDES = (
    ('hidden', re.compile(_RECEIVER + r'\s*\??\.\s*hidden\s*=\s*true\b')),
    ('hidden', re.compile(_RECEIVER + r'\s*\??\.\s*setAttribute\s*\(\s*[\'"]hidden[\'"]')),
    ('display', re.compile(_RECEIVER + r'\s*\??\.\s*style\s*\.\s*display\s*=\s*[\'"`]none[\'"`]')),
)
_SHOWS = {
    'hidden': re.compile(_RECEIVER + r'\s*\??\.\s*(?:hidden\s*=(?!=)(?!\s*true\b)|(?:removeAttribute|toggleAttribute)\s*\(\s*[\'"]hidden[\'"])'),
    'display': re.compile(_RECEIVER + r'\s*\??\.\s*(?:style\s*\.\s*display\s*=(?!=)(?!\s*[\'"`]none[\'"`]\s*(?:[;,})\n]|$))|style\s*\.\s*cssText\s*=|style\s*=(?!=)|'
                          r'style\s*\.\s*(?:removeProperty|setProperty)\s*\(|(?:removeAttribute|setAttribute)\s*\(\s*[\'"]style[\'"]|'
                          r'(?:show|fadeIn|slideDown|toggle)\s*\()'),
}
# A show of an element this scan cannot name (rows[0].hidden = false, banner().hidden = false): counted without a receiver.
_SHOWN_BARE = {'hidden': re.compile(r'\.\s*hidden\s*=(?!=)(?!\s*true\b)|\.\s*(?:removeAttribute|toggleAttribute)\s*\(\s*[\'"]hidden[\'"]'),
               'display': re.compile(r'\.\s*style\s*\.\s*display\s*=(?!=)(?!\s*[\'"`]none[\'"`])')}
_OPAQUE_SHOW = re.compile(r'\bObject\s*\.\s*assign\s*\([^,()]*\.\s*style\b|\breplaceWith\s*\(|\bouterHTML\s*=(?!=)|\bcloneNode\s*\(|'
                          r'\bstyle\s*\[|\[\s*[\'"]hidden[\'"]\s*\]|\.\s*(?:prop|attr|removeAttr|css)\s*\(\s*(?:\{|[\'"](?:hidden|style|display)[\'"])')
_SERVER_MARKUP = re.compile(r'\.\s*text\s*\(\s*\)|\bDOMParser\b|\.\s*load\s*\(\s*[\'"`]|\bhx-(?:get|post|swap)\b')
_REPLACES = re.compile(r'\b(?:innerHTML|outerHTML)\s*=(?!=)|\binsertAdjacentHTML\s*\(|\.\s*(?:html|load|replaceChildren)\s*\(|\bhx-(?:get|post|swap)\b')
_DONE_ONCE = re.compile(r'\bonce\s*:\s*true\b')
_DISABLES = re.compile(r'\.\s*disabled\s*=\s*true\b')
_ENABLES = re.compile(r'\.\s*disabled\s*=(?!=)(?!\s*true\b)|removeAttribute\s*\(\s*[\'"]disabled')
_LISTENER = re.compile(r'\baddEventListener\s*\(\s*[\'"`](?!(?:load|DOMContentLoaded|pageshow)[\'"`])|(?<![\w$])setInterval\s*\(')
_ON_EVENT = re.compile(r'\.\s*on(?:click|submit|change|input|key\w+|pointer\w+|mouse\w+|touch\w+)\s*=(?!=)\s*')
_LEAVES_PAGE = re.compile(r'\blocation\b|\.\s*submit\s*\(|\bhistory\s*\.')
_WRITES = re.compile(_RECEIVER + r'\s*\??\.\s*(?:textContent|innerText|innerHTML)\s*=(?!=)')
_TIMER = re.compile(r'(?<![\w$.])(?:window\s*\.\s*)?setTimeout\s*\(')
_NAMED_CALLBACK = re.compile(r'\s*([\w$]+)\s*,')


class _Script:
    """One script with the views app_states reads it by."""

    def __init__(self, where: str, text: str):
        from . import app_states as A
        self.where = where
        self.code, self.masked = A.scan_js(text[:A.MAX_FILE_CHARS])
        self.functions = A._functions(self.masked)
        self.line = lambda pos: A._line(text, pos)

    def matches(self, pattern, start: int = 0, end: int | None = None):
        """Matches of `pattern` that begin in code, not inside a string or a comment."""
        for m in pattern.finditer(self.code, start, len(self.code) if end is None else end):
            if self.masked[m.start()] != ' ':
                yield m

    def scope(self, pos: int):
        from . import app_states as A
        return A._innermost(self.functions, pos)

    def element(self, receiver: str, pos: int) -> str | None:
        """'#banner' for an element this script reaches by a fixed id or selector, or None when that cannot be told: a
        parameter, a member of an object, or a name given more than one value."""
        looked = _LOOKUP.fullmatch(' '.join(receiver.split()))
        if looked:
            return self._selected(looked)
        if not re.fullmatch(r'[\w$]+', receiver):
            return None
        scope = self.scope(pos)
        if scope is not None and re.search(r'(?<![\w$])' + re.escape(receiver) + r'(?![\w$])', self._parameters(scope)):
            return None
        given = re.compile(r'(?<![\w$.])' + re.escape(receiver) + r'\s*=(?![=>])\s*')
        inside = list(self.matches(given, scope[2], scope[3])) if scope is not None else []
        values = set()
        for m in inside or list(self.matches(given)):
            looked = _LOOKUP.match(self.code, m.end())
            rest = self.code[looked.end():looked.end() + 40].lstrip(' \t') if looked else ''
            values.add(self._selected(looked) if looked and not rest.startswith(('.', '?', '[', '|', '&')) else None)
        return values.pop() if len(values) == 1 else None

    def _parameters(self, scope) -> str:
        return self.masked[scope[1]:scope[2]].split('(', 1)[-1]

    def _selected(self, looked) -> str | None:
        how, value = looked.group(1), looked.group(3).strip()
        if how == '$' and not value.startswith(('#', '.', '[')):
            how = 'getElementById' if re.search(r'(?<![\w$])\$\s*=\s*[^;\n]*getElementById', self.code) else 'querySelector'
        return f'#{value}' if how == 'getElementById' else value


def _message_never_returns(repository: dict, context: dict) -> list:
    """skill.ui_states: "A status/banner element that is hidden after a timeout must be made visible again on every later
    message" -- the founder's library site (v_f65e904334): the second message was never seen.

    A finding needs all of: a timer hides the element and does not leave the page; the named function that starts the timer
    writes its own parameter into the element (say(text): a function made to be called again; a splash or a fixed text is
    not); and nothing in the product, whichever file it is in, shows the element again in that same way."""
    from .skill_units.gate import pages as pages_of
    product = _product(repository)
    pages = _page_scripts(product)
    if not pages:
        raise NotJudged('the product has no script')
    scripts = list({where: _Script(where, text) for _, texts in pages for where, text in texts}.values())
    if any(True for s in scripts for _ in s.matches(_OPAQUE_SHOW)):
        raise NotJudged('elements are replaced or styled by name here: what is shown cannot be followed')
    markup = '\n'.join([html for _, html in pages_of(product)] + [s.code for s in scripts])
    shown = {how: [o.element(m['recv'], m.start()) for o in scripts for m in o.matches(rx)] for how, rx in _SHOWS.items()}
    for how, rx in _SHOWN_BARE.items():
        if sum(1 for o in scripts for _ in o.matches(rx)) > sum(1 for o in scripts for m in o.matches(_SHOWS[how])
                                                                if rx.search(m.group(0))):
            shown[how].append(None)
    if any(True for s in scripts for _ in s.matches(_REPLACES)) and any(True for s in scripts for _ in s.matches(_SERVER_MARKUP)):
        raise NotJudged('the server sends parts of the screen: the element may come back with them')
    if any(True for s in scripts for _ in s.matches(_DONE_ONCE)) or (
            any(True for s in scripts for _ in s.matches(_DISABLES)) and not any(True for s in scripts for _ in s.matches(_ENABLES))):
        raise NotJudged('an action here can be done once: its message may be the only one')
    again = _run_by_an_event(scripts, markup)
    out, seen = [], set()
    for s in scripts:
        for timer in s.matches(_TIMER):
            caller = s.scope(timer.start())
            if caller is None or caller[0] not in again:
                continue                                  # a greeting or a message written by the server: shown once per page
            for how, element, pos in _hidden_by(s, timer):
                if element in shown[how] or None in shown[how]:
                    continue
                name = re.escape(re.sub(r'^[#.]', '', element))
                if any(re.search(r'\bid\s*=\s*\\?["\']' + name + r'\\?["\']', o.code) for o in scripts):
                    continue                             # a script writes the element's own markup again
                if re.search(r'\bon\w+\s*=\s*(?:"[^"]*(?<![\w-])' + name + r'(?![\w-])|\'[^\']*(?<![\w-])' + name + r'(?![\w-]))', markup):
                    continue                             # an onclick="..." in the page reaches it
                where = _located(product, f'{s.where}:{s.line(pos)}')
                if (where, element) in seen:
                    continue
                seen.add((where, element))
                undo = 'hidden = false' if how == 'hidden' else 'style.display = ""'
                out.append(_finding(
                    'skill.ui_states', where,
                    f'the message element {element} is hidden by a timer and nothing shows it again: the first message is '
                    'seen, every later one is written into a hidden element',
                    f'in the function that writes the message, set {undo} on {element} before writing, and clear the '
                    'previous timer (clearTimeout) so it cannot hide the new message', element + how))
    return out


def _run_by_an_event(scripts: list, markup: str) -> set[str]:
    """The names of the functions something the visitor does (or an interval) runs, itself or through another function: only
    these can speak a second time on the same page. A script that names no such function gives an empty set."""
    from . import app_states as A
    bodies = []                                           # what runs on an event: (script, start, end)
    for s in scripts:
        for m in s.matches(_LISTENER):
            opened = s.masked.find('(', m.start())
            close = A.match(s.masked, opened)
            bodies.append((s, opened, close if close > 0 else opened))
        for m in s.matches(_ON_EVENT):
            inside = [f for f in s.functions if m.end() <= f[1] <= m.end() + 12]
            stop = inside[0][3] if inside else m.end() + 60
            bodies.append((s, m.end(), stop))
    attributes = ' '.join(
        re.findall(r'(?<![\w-])on(?!load\b)[a-z]+\s*=\s*("[^"]*"|\'[^\']*\')', markup))
    named = [(f, s) for s in scripts for f in s.functions if f[0]]
    words = set(re.findall(r'[\w$]+', attributes))
    for s, a, b in bodies:
        words |= set(re.findall(r'[\w$]+', s.masked[a:b]))
    run, more = set(), True
    while more:                                           # each turn adds a function or stops
        more = False
        for f, s in named:
            if f[0] in words and f[0] not in run:
                run.add(f[0])
                words |= set(re.findall(r'[\w$]+', s.masked[f[2]:f[3]]))
                more = True
    return run


def _hidden_by(s: _Script, timer) -> list[tuple[str, str, int]]:
    """[(how, element, position)] of the message elements this timer hides."""
    from . import app_states as A
    close = A.match(s.masked, timer.end() - 1)
    if close < 0:
        return []
    start, end = timer.end(), close
    named = _NAMED_CALLBACK.match(s.masked, start, end)
    if named:
        bodies = sorted({(f[2], f[3]) for f in s.functions if f[0] == named.group(1)})      # a function can be listed twice
        if len(bodies) != 1:
            return []
        start, end = bodies[0]
    caller = s.scope(timer.start())
    if caller is None:
        return []
    if _LEAVES_PAGE.search(s.masked, start, end):
        return []
    parameters = set(re.findall(r'[\w$]+', s._parameters(caller)))
    written = set()
    for m in s.matches(_WRITES, caller[2], caller[3]):
        stop = re.compile(r'[;\n]').search(s.masked, m.end())
        if parameters & set(re.findall(r'[\w$]+', s.masked[m.end():stop.start() if stop else caller[3]])):
            written.add(s.element(m['recv'], m.start()))
    written.discard(None)
    out = []
    for how, pattern in _HIDES:
        for m in s.matches(pattern, start, end):
            element = s.element(m['recv'], m.start()) or s.element(m['recv'], timer.start())
            if element in written:
                out.append((how, element, m.start()))
    return out


_POST = re.compile(r'\bmethod\s*:\s*([\'"`])\s*POST\s*\1', re.I)
_BLOCKS_RESEND = re.compile(
    r'\.\s*disabled\s*=(?!=)|(?:set|toggle)Attribute\s*\(\s*[\'"](?:disabled|inert|aria-busy|aria-disabled)[\'"]|\.\s*inert\s*=(?!=)|'
    r'\bonce\s*:\s*true|if\s*\(\s*!?\s*[\w$.]*(?:busy|sending|submitting|saving|pending|in_?flight|loading|locked)[\w$]*\s*[)&|]', re.I)


def _second_send_open(repository: dict, context: dict) -> list:
    """skill.ui_states: "Prevent double submission (disable the button while a request is running)". A page that sends a POST
    and in none of whose scripts anything is disabled or guarded while a request runs."""
    from . import app_states as A
    pages = _page_scripts(_product(repository))
    sends, out = 0, []
    for _, texts in pages:
        scripts = [_Script(where, text) for where, text in texts]
        first = None
        for s in scripts:
            for call in s.matches(A._FETCH):
                close = A.match(s.masked, call.end() - 1)
                if close > 0 and _POST.search(s.code, call.end(), close):
                    sends += 1
                    first = first or (s, call)
        if first is None or any(True for s in scripts for _ in s.matches(_BLOCKS_RESEND)):
            continue
        s, call = first
        out.append(_finding('skill.ui_states', _located(_product(repository), f'{s.where}:{s.line(call.start())}'),
                            'a second click while the request runs sends the form again: nothing is disabled or guarded',
                            'disable the submit button before the request and enable it again in finally',
                            s.code[call.start():call.start() + 80]))
    if not sends:
        raise NotJudged('no page sends a POST with fetch')
    return out


def _data_states_missing(repository: dict, context: dict) -> list:
    """skill.ui_states: an empty, a loading and an error state on every screen that loads data (the APP_STATES scan)."""
    product = _product(repository)
    if not _app_states(product, context).get('data_screens'):
        raise NotJudged('no page loads data with fetch')
    return _from_app_states('skill.ui_states', ('APP_NO_LOADING_STATE', 'APP_NO_EMPTY_STATE', 'APP_NO_ERROR_STATE'),
                            product, context)


# ----------------------------------------------------------------------------------------------- skill.error_resilience

def _server_error_exposed(repository: dict, context: dict) -> list:
    """skill.error_resilience: "never a traceback page". The APP_STATES scan of the server's Python."""
    product = _product(repository)
    scan = _app_states(product, context)
    if not scan.get('server_files'):
        raise NotJudged('no Python server file')
    return _from_app_states('skill.error_resilience', ('APP_TRACEBACK_TO_CLIENT', 'APP_DEBUG_ON', 'APP_SERVER_ERROR_NOT_JSON'),
                            product, context)


def _failed_request_silent(repository: dict, context: dict) -> list:
    """skill.error_resilience: "The page handles a failed fetch by showing the error". A data request that nothing catches
    (the APP_STATES scan of the scripts)."""
    product = _product(repository)
    if not _app_states(product, context).get('data_screens'):
        raise NotJudged('no page loads data with fetch')
    return _from_app_states('skill.error_resilience', ('APP_FETCH_UNHANDLED',), product, context)


def _failed_answer_shown(repository: dict, context: dict) -> list:
    """The same scan: an answer used without looking at its status, and the error's own text written into the page."""
    product = _product(repository)
    if not _app_states(product, context).get('data_screens'):
        raise NotJudged('no page loads data with fetch')
    return _from_app_states('skill.error_resilience', ('APP_STATUS_UNCHECKED', 'APP_RAW_ERROR_SHOWN'), product, context)


_HTTP_METHOD = re.compile(r'do_(?:GET|POST|PUT|PATCH|DELETE)')
_WHOLE_REQUEST = {'handle', 'handle_one_request', '__getattribute__', '__getattr__'}
_SQL = re.compile(r'\s*(?:SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|REPLACE|WITH|BEGIN|COMMIT|PRAGMA)\b', re.I)
_CATCHES = {'json': {'Exception', 'BaseException', 'ValueError', 'JSONDecodeError'},
            'database': {'Exception', 'BaseException'}}


def _names(node) -> set[str]:
    if node is None:
        return {'BaseException'}
    parts = node.elts if isinstance(node, ast.Tuple) else [node]
    return {p.attr if isinstance(p, ast.Attribute) else getattr(p, 'id', '') for p in parts}


def _caught_by(node) -> set[str]:
    """The exceptions an `except` names. A name that is no exception this scan knows (DB_ERRORS = (ValueError, ...), a class of the
    product) may stand for any of them, so it is taken as catching everything."""
    import builtins
    names = _names(node)
    unknown = [n for n in names if not n.endswith('Error') and not isinstance(getattr(builtins, n or '-', None), type)]
    return names | ({'BaseException'} if unknown else set())


def _risk(call: ast.Call) -> str | None:
    f = call.func
    if isinstance(f, ast.Attribute) and f.attr in ('loads', 'load') and isinstance(f.value, ast.Name) and f.value.id == 'json':
        return None if call.args and isinstance(call.args[0], ast.Constant) else 'json'
    if isinstance(f, ast.Attribute) and f.attr in ('execute', 'executemany', 'executescript'):
        said = call.args[0] if call.args else None
        if isinstance(said, ast.JoinedStr) and said.values:
            said = said.values[0]
        # SQL written in the call: .execute() of something else is not a database, and a ROLLBACK inside the handler of a failed
        # statement is the care this check asks for
        if isinstance(said, ast.Constant) and isinstance(said.value, str) and _SQL.match(said.value):
            return 'database'
    return None


def _plain_context(node) -> bool:
    """A `with` that is known not to swallow an exception: a file, a connection, a lock held by name."""
    if not isinstance(node, ast.Call):
        return isinstance(node, (ast.Name, ast.Attribute))
    f = node.func
    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')
    return name in ('open', 'connect', 'closing', 'cursor', 'Lock', 'RLock')


class _Server:
    """The functions of the product's Python files, followed from a request method to what can fail in it."""

    def __init__(self, product: dict):
        self.trees, self.functions, self.imports, self._known = {}, {}, {}, {}
        for path, text in sorted(product.items()):
            if not path.endswith('.py'):
                continue
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue                                  # the consistency gate blocks a file that does not compile
            self.trees[path] = tree
            self.functions[path] = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
            names = self.imports[path] = {}
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and n.module:
                    names.update({a.asname or a.name: (n.module, a.name) for a in n.names})
                elif isinstance(n, ast.Import):
                    names.update({a.asname or a.name: (a.name, None) for a in n.names})

    def _module(self, name: str) -> str | None:
        path = name.replace('.', '/') + '.py'
        return path if path in self.trees else None

    def callee(self, call: ast.Call, path: str, methods: dict):
        """(path, function, is it a method) of a call this scan can follow, or None."""
        f = call.func
        if isinstance(f, ast.Name):
            if f.id in self.functions[path]:
                return path, self.functions[path][f.id], False
            module, name = self.imports[path].get(f.id, (None, None))
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id == 'self':
                return (path, methods[f.attr], True) if f.attr in methods else None
            module, inner = self.imports[path].get(f.value.id, (None, None))
            module, name = (f'{module}.{inner}' if module and inner else module), f.attr
        else:
            return None
        target = self._module(module) if module and name else None
        return (target, self.functions[target][name], False) if target and name in self.functions[target] else None

    def unguarded(self, function, path: str, methods: dict, caught: frozenset = frozenset(), depth: int = 0,
                  seen: tuple = ()) -> list[tuple[str, str, int]]:
        """[(kind, path, line)] of what can fail in `function` with nothing on the way that catches it."""
        if depth > MAX_CALL_DEPTH or function in seen or function.decorator_list:
            return []                                     # a decorator may catch everything: not followed
        key = (path, id(function), caught, depth)
        if key in self._known:
            return self._known[key]
        out = []

        def visit(node, caught):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                return
            if isinstance(node, ast.Try):
                named = set().union(*(_caught_by(h.type) for h in node.handlers)) if node.handlers else set()
                for child in node.body:
                    visit(child, caught | named)
                for child in [*node.handlers, *node.orelse, *node.finalbody]:
                    visit(child, caught)
                return
            if isinstance(node, ast.With) and not all(_plain_context(i.context_expr) for i in node.items):
                return                                    # suppress(...) or the product's own context manager may catch it
            if isinstance(node, ast.Call):
                kind = _risk(node)
                # a named database error (sqlite3.IntegrityError) is taken as handled: the author thought of the failure
                if kind and not (_CATCHES[kind] & caught) and not (
                        kind == 'database' and any(n.endswith('Error') and n not in ('ValueError', 'KeyError', 'TypeError', 'JSONDecodeError')
                                                   for n in caught)):
                    out.append((kind, path, node.lineno))
                target = self.callee(node, path, methods)
                if target:
                    out.extend(self.unguarded(target[1], target[0], methods if target[2] else {}, frozenset(caught), depth + 1,
                                              (*seen, function)))
            for child in ast.iter_child_nodes(node):
                visit(child, caught)

        for statement in function.body:
            visit(statement, caught)
        self._known[key] = out
        return out


def _wraps_a_method(node) -> bool:
    """do_POST = safe(do_POST), H.do_POST = safe(H.do_POST) or setattr(H, name, ...): the method that runs is another one."""
    if isinstance(node, ast.Assign) and not isinstance(node.value, ast.Name):
        return any(_HTTP_METHOD.fullmatch(getattr(t, 'attr', getattr(t, 'id', '')) or '') for t in node.targets)
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'setattr'


def _request_can_drop(repository: dict, context: dict) -> list:
    """skill.error_resilience: "Every request handler is wrapped ... never a dropped connection". In an http.server handler an
    exception nobody catches closes the connection with no answer. A finding is a do_X method from which a body parse or a
    database statement is reached with no try that catches its failure anywhere on the way."""
    server = _Server(_product(repository))
    handlers, out = 0, []
    bases = {name for tree in server.trees.values() for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for b in c.bases for name in _names(b)}
    wrapped = any(_wraps_a_method(n) for tree in server.trees.values() for n in ast.walk(tree))
    for path, tree in server.trees.items():
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            if not any(name.endswith('HTTPRequestHandler') for b in cls.bases for name in _names(b)):
                continue
            methods = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
            for n in cls.body:
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Name) and n.value.id in methods:
                    methods.update({t.id: methods[n.value.id] for t in n.targets if isinstance(t, ast.Name)})
            handlers += 1
            if _WHOLE_REQUEST & set(methods) or wrapped or cls.decorator_list or len(cls.bases) > 1 or cls.name in bases:
                continue                                  # the request is, or may be, wrapped above the methods
            for name, function in methods.items():
                if not _HTTP_METHOD.fullmatch(name) or function.decorator_list:
                    continue
                for kind, where, line in server.unguarded(function, path, methods):
                    what = 'parses JSON' if kind == 'json' else 'runs a database statement'
                    out.append(_finding(
                        'skill.error_resilience', f'{where}:{line}',
                        f'{name} ({path}:{function.lineno}) {what} at {where}:{line} and nothing catches a failure: the '
                        'connection is closed with no answer and the user sees nothing',
                        f'wrap the body of {name} in try/except Exception: log it with a request id and answer 500 with JSON '
                        '{"error": "<a sentence for the user>"}' + ('; answer 400 for a body that is not JSON' if kind == 'json' else ''),
                        f'{name}{where}{kind}'))
                    break                                 # one per method: the repair is one try around it
    if not handlers:
        raise NotJudged('no http.server request handler: another framework answers an exception itself')
    return out


# ----------------------------------------------------------------------------------------------- skill.request_fidelity

_SIGN_IN_WORDS = re.compile(r'ניהול|אזור\s+אישי|דשבורד|\bdashboard\b|\bprivate\b|\bmanager\b|התחבר|כניסה\s+(?:ל|של\s+)?(?:מנהל|צוות|עובד|אדמין)|סיסמ|אדמין|פאנל\s+ניהול|\blog-?\s?in\b|\bsign[- ]?in\b|\badmin\b|\bpassword\b|'
                            # a code only some people have is a sign-in under another name
                            r'(?<![א-ת])[בו]?קוד(?![א-ת])|רק\s+אני|\bPIN\b|\bcode\b|\bback[- ]?office\b|\bonly\s+(?:me|I)\b', re.I)
_PASSWORD_FIELD = re.compile(r'<input\b[^>]*\btype\s*=\s*["\']?password\b[^>]*>', re.I)
_SIGN_IN_FORM = re.compile(r'autocomplete\s*=\s*["\']?current-password|התחבר|כניסה\s+ל(?:מערכת|חשבון|אזור)|הרשמה|تسجيل\s+(?:ال)?دخول|'
                           r'\blog[- ]?in\b|\bsign[- ]?(?:in|up)\b', re.I)
_OTHER_SECRET = re.compile(r'wi-?fi|(?<![א-ת])[הלב]?רשת(?![א-ת])|הצפנ|\bnetwork\b|\bencrypt|\bdecrypt', re.I)      # a password that is not of this product
_FORM = re.compile(r'<form\b.*?</form\s*>', re.I | re.S)
_SIGN_IN_ROUTE = re.compile(r'/(?:api/)?(?:auth/)?(?:login|log-in|signin|sign-in|logout)/?')


def _approved(context: dict) -> str:
    return context.get('approved_request') or context.get('request') or ''


def _brief_block(text: str) -> str:
    """The last approved-brief block the platform wrote, or ''."""
    from .discovery import BRIEF_MARKER
    found = list(re.finditer(r'(?m)^' + re.escape(BRIEF_MARKER) + r' \(binding; fingerprint [a-f0-9]{16}\) ---$', text))
    return text[found[-1].end():] if found else ''


def _require_no_sign_in(context: dict) -> None:
    """Returns when the request plainly excludes sign-in; otherwise says why it cannot be told."""
    from .product_architect import _NO_LOGIN, _collects_visitor_contact_data, no_login_requested
    text = _approved(context)
    if not no_login_requested(text):
        raise NotJudged('the request does not exclude sign-in')
    if _collects_visitor_contact_data(text):
        raise NotJudged('the request collects visitor details: the owner may need a sign-in to read them')
    # the platform's own line ("Sign-in: NONE. Do not add login, sessions, or accounts.") is not a mention of sign-in
    said = _NO_LOGIN.sub(' ', re.sub(r'(?m)^Sign-in: NONE\b.*$', ' ', text))
    if _SIGN_IN_WORDS.search(said):
        raise NotJudged('the request excludes sign-in in one place and mentions it in another')


_NO_SIGN_IN_FIX = ('the customer asked for no sign-in: remove the sign-in form, its route, the session code and the tests of them, and '
                   'open the pages it guarded')


def _excluded_sign_in_page(repository: dict, context: dict) -> list:
    """skill.request_fidelity: "If the request says there is no login, do not add sign-up, login ... anywhere". The page."""
    from .skills_runtime import _pages
    _require_no_sign_in(context)
    pages = _pages(_product(repository), context)
    if not pages:
        raise NotJudged('no page was served or found')
    out = []
    for path, page in pages.items():
        # a password field alone is not a sign-in (a Wi-Fi code, a key the visitor types): it, or its form, has to say so
        forms = [f.span() for f in _FORM.finditer(page)]
        m = next((field for field in _PASSWORD_FIELD.finditer(page) if _SIGN_IN_FORM.search(field.group(0)) or any(
            a < field.start() < b and _SIGN_IN_FORM.search(page, a, b) for a, b in forms)
                  if not any(a < field.start() < b and _OTHER_SECRET.search(page, a, b) for a, b in forms)), None)
        if m:
            where = path if path.startswith('(') else f"{path}:{page.count(chr(10), 0, m.start()) + 1}"
            out.append(_finding('skill.request_fidelity', where,
                                f'the request excludes sign-in and the page has a sign-in form: {redact_secrets(m.group(0))[:120]}',
                                _NO_SIGN_IN_FIX, m.group(0)))
    return out


_ANSWERS_NO = {301, 302, 303, 307, 308, 403, 404, 410}
_SIGNS_IN = re.compile(r'passw|session|cookie|token|credential|sign_?in|log_?in(?![\'"/])', re.I)


def _sign_in_routes(tree) -> list[tuple[int, str]]:
    def literals(node):
        return [(n.lineno, n.value) for n in ast.walk(node)
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and _SIGN_IN_ROUTE.fullmatch(n.value)]

    def refused(body) -> bool:
        said = ' '.join(ast.unparse(b) for b in body)
        return bool({n.value for b in body for n in ast.walk(b) if isinstance(n, ast.Constant) and type(n.value) is int} & _ANSWERS_NO
                    ) and not _SIGNS_IN.search(said)
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.If) and any(isinstance(c, ast.Compare) and re.search(r'path|route|url', ast.unparse(c), re.I) for c in ast.walk(n.test)):
            out += [] if refused(n.body) else literals(n.test)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            named = [x for d in n.decorator_list if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) for x in literals(d)]
            out += [] if refused(n.body) else named
    return out


def _excluded_sign_in_route(repository: dict, context: dict) -> list:
    """The same exclusion in the server: "/login" compared with the path of the request, or named by a route decorator, and
    answered. A call to another service's /login, and an old address sent home or refused, are not a sign-in."""
    _require_no_sign_in(context)
    trees = _Server(_product(repository)).trees
    if not trees:
        raise NotJudged('no Python server file')
    out = []
    for path, tree in trees.items():
        lines = sorted(_sign_in_routes(tree))
        if lines:
            line, route = lines[0]
            out.append(_finding('skill.request_fidelity', f'{path}:{line}',
                                f'the request excludes sign-in and the server has a sign-in route {route!r}', _NO_SIGN_IN_FIX, route))
    return out


_SCRIPTS = {'Hebrew': re.compile(r'[\u05D0-\u05EA]'), 'Arabic': re.compile(r'[\u0621-\u064A]')}
_LETTER = re.compile(r'[^\W\d_]')
_OTHER_LANGUAGE = re.compile(
    r'דו[- ]?לשוני|רב[- ]?לשוני|תרגום|מתורגם|שפות|שפה|עברית\s+ו|(?:אנגל|רוס|ערב|צרפת|ספרד|גרמנ|איטלק|אמהר|פורטוגז|פורטוגל|סינ|יפנ|יידיש|'
    r'אוקראינ|רומנ|הונגר|פולנ|טורק|פרס|תאילנד|קוריא|הולנד|יוונ)ית?(?![א-ת])|יידיש|לועזי|'
    r'אמריקא[יו]|אירופ|בינלאומי|חו["״]ל|תייר|(?-i:\b(?:EN|HE|AR|RU|FR)\b)|'
    r'لغ[اةت]|[إا]نجليزي|عبري|فرنسي|روسي|[أا]لماني|[إا]سباني|ترجم|'
    r'\b(?:english|hebrew|arabic|russian|french|german|spanish|bilingual|languages?|translat\w*)\b', re.I)
_BRIEF_LANGUAGE = re.compile(r'(?m)^Language: (?P<said>[^;\n]+)')
_CODE = re.compile(r'<(code|pre|kbd|samp)\b.*?</\1\s*>', re.I | re.S)
MIN_PAGE_LETTERS = 200          # fewer letters than this say nothing about the language of a page
MIN_SHARE = 0.3                 # a Hebrew page with Latin brand names, code or units stays well above it
WRITTEN_LETTERS = 40            # this many letters of the language are its headings and buttons: the rest may be names of records or whiskies


def _language_of(text: str) -> str | None:
    """'Hebrew' or 'Arabic' when at least half the letters are; None otherwise."""
    letters = len(_LETTER.findall(text))
    return next((name for name, rx in _SCRIPTS.items() if letters and len(rx.findall(text)) * 2 >= letters), None)


def _page_in_another_language(repository: dict, context: dict) -> list:
    """skill.request_fidelity: "Keep the request language for every user-facing text". A Hebrew or Arabic request whose page
    is written in other letters."""
    from .discovery import BRIEF_MARKER
    from .skill_units import text_nodes
    from .skills_runtime import _pages
    whole = _approved(context)
    said = whole.split(BRIEF_MARKER)[0].strip() or whole   # the customer's words; the brief block is the platform's English
    language = _language_of(said)
    approved = _BRIEF_LANGUAGE.search(_brief_block(whole))
    if approved and not (language == 'Hebrew' and approved['said'].strip() == 'Hebrew, right-to-left'):
        raise NotJudged(f"the approved brief sets the language: {approved['said'].strip()[:60]}")
    if language is None:
        raise NotJudged('the request is not written in Hebrew or Arabic')
    if _OTHER_LANGUAGE.search(said):
        raise NotJudged('the request speaks about languages')
    judged, out = 0, []
    for path, page in _pages(_product(repository), context).items():
        text = ' '.join(text_nodes(_CODE.sub(' ', page)))
        letters = len(_LETTER.findall(text))
        if letters < MIN_PAGE_LETTERS:
            continue
        judged += 1
        written = len(_SCRIPTS[language].findall(text))
        share = written / letters
        if share < MIN_SHARE and written < WRITTEN_LETTERS:
            out.append(_finding('skill.request_fidelity', path,
                                f'the request is in {language} and only {share:.0%} of the page\'s letters are: "{redact_secrets(text)[:80]}"',
                                f'write every text the visitor sees in {language}; keep only brand names as they are', text[:200]))
    if not judged:
        raise NotJudged(f'no page with {MIN_PAGE_LETTERS} letters of visible text')
    return out


_INTEGRATION_ON_PAGE = {
    'integration.payment': ('payments', re.compile(r'(?:src|action)\s*=\s*["\']https?://(?:[\w-]+\.)*(?:stripe\.com|paypal\.com|paypalobjects\.com|payplus\.co\.il|tranzila\.com|'
                                                   r'cardcom\.solutions|meshulam\.co\.il)[/"\']', re.I)),
    'integration.maps': ('an embedded map', re.compile(r'<iframe\b[^>]*\bsrc\s*=\s*["\']https?://(?:www\.)?(?:google\.[a-z.]+/maps|maps\.google\.|openstreetmap\.org)|'
                                                       r'<script\b[^>]*\bsrc\s*=\s*["\']https?://maps\.googleapis\.com', re.I)),
}


def _excluded_integration_on_page(repository: dict, context: dict) -> list:
    """skill.request_fidelity: a payment form or a map on the page after the customer chose, in the approved brief, to build
    without it (product_architect.read_customer_exclusions). A link to a map, a phone or a payment page is not an integration."""
    from .product_architect import read_customer_exclusions
    from .skills_runtime import _pages
    keys = [e['key'] for e in read_customer_exclusions(_approved(context)) if e['key'] in _INTEGRATION_ON_PAGE]
    if not keys:
        raise NotJudged('the approved brief excludes no payment and no map')
    out = []
    for path, page in _pages(_product(repository), context).items():
        for key in keys:
            name, pattern = _INTEGRATION_ON_PAGE[key]
            m = pattern.search(page)
            if m:
                where = path if path.startswith('(') else f"{path}:{page.count(chr(10), 0, m.start()) + 1}"
                out.append(_finding('skill.request_fidelity', where,
                                    f'the customer chose to build without {name} and the page has it: {redact_secrets(m.group(0))[:120]}',
                                    f'remove {name} from the page, with the code and tests that serve it', m.group(0)))
    return out


# -------------------------------------------------------------------------------------- the code writer's `run` (codegen_tools)
# The same checks on every version the writer runs. No model call. Nothing here fails a run or ranks a version. `report`
# only records (the writer's prompts are those of `off`); `repair` also tells the writer, so he fixes what is real while he
# works. With the flag off every function returns None or {}.

MAX_WRITER_FINDINGS = 10        # told to the writer per run; what is left out is counted
MAX_WRITER_CHARS = 300          # of a path, a problem and a fix each
MAX_RECORDED = 20               # rows per list of one skill in the evidence
MAX_JUDGED = 20                 # file names per check in the evidence
# Never told to the writer, only recorded: whether the request keeps a private area is read from free text, and a false alarm
# here makes the writer remove a sign-in the customer asked for.
NOT_FOR_THE_WRITER = frozenset({'skill.request_fidelity'})
WRITER_NOTE = ('Found by checks that only read the code; they do not fail a run and can be wrong. Check each against the '
               'request, fix the real ones at that file and line ("fix" says how), never remove what the customer asked for, '
               'then run again. "checked_this_run": false = found by an earlier run and not looked at by this one.')
NO_LINE_NOTE = (' "line": null names no line: search for what the problem quotes. "(served page /)" is no file: it is what '
                'GET / answers, so change the file that builds it.')
_JUDGED = ('FINDINGS', 'NO_FINDINGS')


def _files_read(probe: str, product: dict, context: dict) -> list[str]:
    """The names this check can have judged in this version: a finding elsewhere was not looked at again. A check the
    manifest says reads no source reads the pages (the served one when the run served it, then no file at all)."""
    from .probe_manifest import SKILL_CHECK_PROBES
    from .skills_runtime import _pages
    if SKILL_CHECK_PROBES[probe]['reads_source'] is None:
        pages = _pages(product, context)
        if probe == _page_in_another_language.__name__:               # a page too short to say anything is not judged
            from .skill_units import text_nodes
            pages = {p: page for p, page in pages.items()
                     if len(_LETTER.findall(' '.join(text_nodes(_CODE.sub(' ', page))))) >= MIN_PAGE_LETTERS}
        return sorted(pages)

    def parses(path: str) -> bool:
        if not path.endswith('.py'):
            return True
        try:
            ast.parse(product[path])
        except (SyntaxError, ValueError):
            return False
        return True
    return sorted(p for p in product if parses(p))


def _looked_at(finding: dict, checked: dict) -> bool:
    """Did this version's run judge the place of this finding?"""
    return any(r['probe'] == finding['probe'] and r['status'] in _JUDGED and finding['file'] in r.get('judged', ())
               for r in checked['records'])


def for_version(executor, repository: dict, spec, chain, redact, earlier: dict | None = None) -> dict | None:
    """The owner's checks on one version the writer ran. None when this build does not run them. `executor` is the build's
    own chain (its review holds the mode), `chain` the fresh one this run used (its preview holds the pages served),
    `earlier` what the last run before this one found: what this one did not look at is carried on."""
    from .behavior_acceptance import find_in_chain
    from .product_review import ProductReviewExecutor
    review = find_in_chain(executor, ProductReviewExecutor)
    if review is None or not review.skill_checks:
        return None
    out = {'mode': review.skill_checks, 'findings': [], 'records': [], 'carried': []}

    def said(text: str) -> str:
        return redact_secrets(redact(text))
    try:
        from .preview_smoke import PreviewReadyExecutor
        from .skills_runtime import WEB_SKILLS
        preview = find_in_chain(chain, PreviewReadyExecutor)
        context = review.skill_context(spec, getattr(preview, 'last_pages', None))
        product = _product(repository)
        for skill in WEB_SKILLS:
            if not skill.owner_checks:
                continue
            found, records = run(skill, repository, context)
            out['records'] += [{**r, 'skill': skill.key, **({'reason': said(r['reason'])} if 'reason' in r else {}),
                                **({'judged': _files_read(r['probe'], product, context)} if r['status'] in _JUDGED else {})}
                               for r in records]
            for f in found:
                path, _, line = f.file.rpartition(':')
                path, line = (path, int(line)) if path and line.isdigit() else (f.file, None)
                out['findings'].append({'skill': skill.key, 'probe': f.probe, 'file': path[:MAX_WRITER_CHARS], 'line': line,
                                        'problem': said(f.problem)[:MAX_WRITER_CHARS], 'fix': said(f.fix)[:MAX_WRITER_CHARS]})
    except Exception as exc:                        # the checks are an addition: a run is never lost to them
        from .verification_verdict import reraise_control
        reraise_control(exc)
        _LOG.exception('SKILL_CHECKS_FOR_WRITER_FAILED')
        out['error'] = said(f'{type(exc).__name__}: {exc}')[:300]
    if earlier:
        listed = {_same(f) for f in out['findings']}
        out['carried'] = [f for f in earlier['findings'] + earlier['carried']
                          if _same(f) not in listed and not _looked_at(f, out)]
    return out


def found_count(checked: dict) -> int:
    """How many findings the checks made, before any list was cut."""
    return sum(r['findings'] for r in checked['records'])


def for_writer(checked: dict | None) -> dict:
    """What a run's result carries of them: nothing outside `repair`, and nothing when there is nothing to fix."""
    if not checked or checked['mode'] != 'repair':
        return {}
    rows = [{**{k: f[k] for k in ('skill', 'file', 'line', 'problem', 'fix')}, **extra}
            for found, extra in ((checked['findings'], {}), (checked['carried'], {'checked_this_run': False}))
            for f in found if f['skill'] not in NOT_FOR_THE_WRITER]
    if not rows:
        return {}
    shown = rows[:MAX_WRITER_FINDINGS]
    made = sum(r['findings'] for r in checked['records'] if r['skill'] not in NOT_FOR_THE_WRITER)
    omitted = made + sum('checked_this_run' in r for r in rows) - len(shown)
    return {'skill_findings': shown,
            'skill_findings_note': WRITER_NOTE + (NO_LINE_NOTE if any(r['line'] is None for r in shown) else ''),
            **({'skill_findings_omitted': omitted} if omitted else {})}


def _same(finding: dict) -> tuple:
    """One finding across versions: lines move with every edit, so they are no part of it."""
    return finding['probe'], finding['file'], re.sub(r':\d+', '', finding['problem'])


def _row(finding: dict) -> dict:
    return {k: finding[k] for k in ('probe', 'file', 'line', 'problem')}


def _gone(first: list, final: list, records: dict) -> list:
    """Of the first version's findings of one skill, those the delivered version no longer has, matched by check and file."""
    had = {_same(f) for f in first}
    kept = {_same(f) for f in final}
    moved = {(k[0], k[2]) for k in kept - had}
    out = []
    for probe, file in sorted({(f['probe'], f['file']) for f in first}):
        record = records.get(probe) or {}
        if record.get('status') not in _JUDGED or file not in record.get('judged', ()):
            continue                                                     # not looked at: nothing is cleared
        if record['findings'] > sum(f['probe'] == probe for f in final):
            continue                                                     # a cut list cannot say what is gone
        here = [f for f in first if (f['probe'], f['file']) == (probe, file)]
        now = sum((f['probe'], f['file']) == (probe, file) for f in final)
        gone = [f for f in here if _same(f) not in kept and (probe, _same(f)[2]) not in moved]
        out += gone if not now else gone[:max(0, len(here) - now)]       # a reworded finding is still there
    return out


def writer_evidence(versions: list, delivered: dict | None) -> dict:
    """{'skill_findings': per skill: found, cleared (the effect), stayed} over the versions in the order they were run, judged
    on the DELIVERED one; {} when no version was checked.

    A finding is `cleared` only when the FIRST version had it and the delivered one does not, and the delivered version's run
    judged its file with the same check: what was not looked at is `unjudged_in_delivered`, never cleared. A finding of a
    version that was not delivered changed nothing. A skill none of whose checks judged the delivered version is
    GUIDANCE_ONLY with the reasons, never clean. The words are skill_effect's. `told_writer` says whether the writer was
    given this skill's findings at all."""
    checked = [v for v in versions if v.get('skills')]
    if not checked or delivered is None or not delivered.get('skills'):
        return {}
    from .skill_effect import CHECKS_RAN_CLEAN, FINDING_CLEARED, FINDING_OPEN, GUIDANCE_ONLY
    from .skills_runtime import WEB_SKILLS
    until = checked[:next(i for i, v in enumerate(checked) if v is delivered) + 1]
    first, final = checked[0]['skills'], delivered['skills']

    def judged(checks: dict, key: str) -> dict:
        return {r['probe']: {'files': r['judged'][:MAX_JUDGED],
                             **({'omitted': len(r['judged']) - MAX_JUDGED} if len(r['judged']) > MAX_JUDGED else {})}
                for r in checks['records'] if r['skill'] == key and 'judged' in r}
    skills = {}
    for skill in (s for s in WEB_SKILLS if s.owner_checks):
        seen: dict = {}                             # finding -> its row as first made
        for version in until:
            for f in version['skills']['findings']:
                if f['skill'] == skill.key:
                    seen.setdefault(_same(f), _row(f))
        records = {r['probe']: r for r in final['records'] if r['skill'] == skill.key}
        now = [f for f in final['findings'] if f['skill'] == skill.key]
        kept = {_same(f) for f in now}
        stayed = [_row(f) for f in now]
        lists = {'found': stayed + [row for key, row in seen.items() if key not in kept],
                 'cleared': [_row(f) for f in _gone([f for f in first['findings'] if f['skill'] == skill.key], now, records)],
                 'stayed': stayed,
                 'unjudged_in_delivered': [row for key, row in seen.items() if key not in kept and not _looked_at(row, final)]}
        status = (FINDING_OPEN if lists['stayed'] or lists['unjudged_in_delivered'] else
                  FINDING_CLEARED if lists['cleared'] else
                  CHECKS_RAN_CLEAN if any(r['status'] in _JUDGED for r in records.values()) else GUIDANCE_ONLY)
        cut = {name: len(rows) - MAX_RECORDED for name, rows in lists.items() if len(rows) > MAX_RECORDED}
        unlisted = {p: r['findings'] for p, r in records.items() if r['findings'] > sum(f['probe'] == p for f in now)}
        skills[skill.key] = {'status': status, 'told_writer': final['mode'] == 'repair' and skill.key not in NOT_FOR_THE_WRITER,
                             **{name: rows[:MAX_RECORDED] for name, rows in lists.items()},
                             'not_judged': [{'probe': p, 'status': r['status'], 'reason': r.get('reason', '')}
                                            for p, r in records.items() if r['status'] not in _JUDGED],
                             'judged_first': judged(first, skill.key), 'judged_delivered': judged(final, skill.key),
                             **({'cut': cut} if cut else {}), **({'found_by_checks_with_cut_lists': unlisted} if unlisted else {})}
    return {'skill_findings': {'version': delivered['version'][:12], 'skills': skills,
                               **({'error': final['error']} if final.get('error') else {})}}


UI_STATES = (_message_never_returns, _second_send_open, _data_states_missing)
ERROR_RESILIENCE = (_server_error_exposed, _failed_request_silent, _failed_answer_shown, _request_can_drop)
REQUEST_FIDELITY = (_excluded_sign_in_page, _excluded_sign_in_route, _page_in_another_language, _excluded_integration_on_page)
