"""Real checks for skills that were prompt text only (docs/design/agents-skills-single-source.md, section 3).

13 of the 20 WEB_SKILLS had no executable check: nothing looked at the built product to see whether the text was followed.
This module holds the checks of `ui_states`, `error_resilience`, `request_fidelity`, `performance_basics` and `landing_conversion`.
`game_2d` gets none: a game build has no product review for a check to run in (investor_app._verification_executor), its kit writes
the loop, the pause, the end screen and the sound button, and game_free/probe.py plays it in a browser. It is not a registry:
each check hangs on its own Skill (`skills_runtime.Skill.owner_checks`), is declared next to every other probe
(`probe_manifest.SKILL_CHECK_PROBES`), runs inside `skills_runtime.static_findings`, and its findings take the path every
static finding takes (product_review -> REVIEW failure -> repair). No model, no network, nothing written.

OMNI_SKILL_CHECKS = off | report | repair, default off, the owner's account only (pricing.owner_account). Any other value raises.
  off      nothing here runs; findings and evidence are what they were
  report   every check runs; every finding is advisory: it is in the build evidence and no repair is asked for
  repair   (acts as `report` today: no check is declared `repairs: True`) a finding of a check declared so blocks the round and goes to the repair with its file and line; a
           check declared `repairs: False` stays report-only, for the reason written beside it in the manifest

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


def _from_app_states(skill: str, codes: tuple, product: dict, context: dict, untrue=lambda finding: False) -> list:
    return [_finding(skill, _located(product, f['where']), f"{f['code']}: {f['why']}", f['fix'], f['code'] + f['where'])
            for f in _app_states(product, context)['findings'] if f['code'] in codes and not untrue(f)]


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
                            product, context, _state_in_another_file(product))


_SETS_STATE = re.compile(r'(?:\bdataset\s*\.\s*state\s*=(?!=)|\bsetAttribute\s*\(\s*[\'"]data-state[\'"]\s*,)([^;\n]{0,200})')
_STATE_WORD = re.compile(r'[\'"`](loading|empty|error)[\'"`]', re.I)


def _state_in_another_file(product: dict):
    """The scan judges a file that only fetches (api.js) with the markup of the pages and without their scripts, and a page without
    the modules it imports, and it reads only a state written as one word (not `state = n ? 'ready' : 'empty'`, not a state passed
    to a function). A state one of those marks is on the screen: is this finding about such a state?"""
    from . import app_states as A
    by_page = dict(_page_scripts(product))
    modules = by_page.pop('(scripts no page names)', [])

    def marks(scripts) -> set[str]:
        code = [A.scan_js(text)[0] for _, text in scripts]
        found = {m.group(1).lower() for c in code for m in A._MARK.finditer(c)}
        set_to = [m.group(1) for c in code for m in _SETS_STATE.finditer(c)]
        if any(not re.search(r'[\'"`]', value) for value in set_to):
            set_to = code                                 # the state comes in a variable: any state named in these scripts may be it
        return found | {m.group(1).lower() for text in set_to for m in _STATE_WORD.finditer(text)}
    imported, every = marks(modules), marks([x for scripts in by_page.values() for x in scripts])

    def shown(finding: dict) -> bool:
        state = next(k for k, code in A.STATE_CODE.items() if code == finding['code'])
        return state in imported or state in marks(by_page.get(finding['where'], [])) or (finding['where'] not in by_page and state in every)
    return shown


# ----------------------------------------------------------------------------------------------- skill.error_resilience

def _server_error_exposed(repository: dict, context: dict) -> list:
    """skill.error_resilience: "never a traceback page". The APP_STATES scan of the server's Python."""
    product = _product(repository)
    scan = _app_states(product, context)
    if not scan.get('server_files'):
        raise NotJudged('no Python server file')
    return _from_app_states('skill.error_resilience', ('APP_TRACEBACK_TO_CLIENT', 'APP_DEBUG_ON', 'APP_SERVER_ERROR_NOT_JSON'),
                            product, context, lambda f: f['code'] == 'APP_TRACEBACK_TO_CLIENT' and _written_to_a_file(product, f['where']))


_LOG_WORD = re.compile(r'(?:^|_)log(?:_|$)', re.I)


def _written_to_a_file(product: dict, where: str) -> bool:
    """Does everything this line sends go to a local file or a log function? The scan reads every `write` as an answer. A name
    counts as a file only when it is bound to open(...) in the same file and to nothing else."""
    from . import app_states as A
    path, _, line = where.rpartition(':')
    if path not in product or not line.isdigit():
        return False
    tree = ast.parse(product[path])
    opens = lambda n: isinstance(n, ast.Call) and getattr(n.func, 'id', getattr(n.func, 'attr', '')) == 'open'
    files, others = set(), set()
    for n in ast.walk(tree):
        bound = ([(n.optional_vars, n.context_expr)] if isinstance(n, ast.withitem) else
                 [(t, n.value) for t in n.targets] if isinstance(n, ast.Assign) else [])
        for target, value in bound:
            if isinstance(target, ast.Name):
                (files if opens(value) else others).add(target.id)
        if isinstance(n, ast.arg):
            others.add(n.arg)
    files -= others

    def local(n) -> bool:
        if isinstance(n, ast.Return):
            return n.value is not None and isinstance(n.value, ast.Call) and local(n.value)
        name = getattr(n.func, 'id', getattr(n.func, 'attr', ''))
        if _LOG_WORD.search(name) or name in ('write_text', 'write_bytes'):
            return True
        receiver = getattr(n.func, 'value', None)
        return name in ('write', 'writelines') and (opens(receiver) or getattr(receiver, 'id', None) in files)
    sinks = [n for n in ast.walk(tree) if getattr(n, 'lineno', 0) == int(line) and
             (isinstance(n, ast.Return) and n.value is not None or isinstance(n, ast.Call) and A._is_response(n))]
    inside = {id(x) for n in sinks if local(n) for x in ast.walk(n) if x is not n}
    return bool(sinks) and all(local(n) or id(n) in inside for n in sinks)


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
                                f'the request excludes sign-in and the page has a sign-in form: {m.group(0)[:120]}',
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
                                f'the request is in {language} and only {share:.0%} of the page\'s letters are: "{text[:80]}"',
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
                                    f'the customer chose to build without {name} and the page has it: {m.group(0)[:120]}',
                                    f'remove {name} from the page, with the code and tests that serve it', m.group(0)))
    return out


# ------------------------------------------------------------------------------------------- skill.performance_basics
_SELECT = re.compile(r'\s*(?:SELECT|WITH)\b', re.I)
_ONE_OFF = re.compile(r'migrat|init|seed|setup|backfill|import|export|backup|schema', re.I)
_BOUNDED = re.compile(r'\bLIMIT\b|\bsqlite_master\b|\binformation_schema\b', re.I)
MAX_INLINE_CHARS = 150_000       # skill.performance_basics: "one HTML document with inline CSS/JS under ~150 KB"
_DATA_URI = re.compile(r'data:[\w.+-]+/[\w.+-]+[;,][^\s"\'()<>]*')


def _reads_with(node) -> str | None:
    """The SELECT text of a database read (x.execute("SELECT ...")), or None."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'execute' and node.args):
        return None
    first = node.args[0]
    if isinstance(first, ast.JoinedStr):
        text = ''.join(v.value if isinstance(v, ast.Constant) else ' ? ' for v in first.values)
    else:
        text = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ''
    return text if _SELECT.match(text) else None


def _own_nodes(root):
    """Every node of a statement or a function, without the functions and classes defined inside it."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(c for c in ast.iter_child_nodes(node)
                     if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)))


def _loaded(node) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _rows_read(function) -> dict[str, str]:
    """{name: SELECT} of the names that hold the rows of a read in this function. A name set from anything else too is left out."""
    held, other = {}, set()
    for n in _own_nodes(function):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            name, sql = n.targets[0].id, _rows_of(n.value, {})
            if sql:
                held[name] = sql
            else:
                other.add(name)
    return {k: v for k, v in held.items() if k not in other}


def _rows_of(node, held: dict) -> str | None:
    """The SELECT whose rows this expression gives, one item per row: the cursor, its fetchall(), a list of either, or a name."""
    if isinstance(node, ast.Name):
        return held.get(node.id)
    if isinstance(node, ast.Call):
        if _reads_with(node):
            return _reads_with(node)
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'fetchall':
            return _rows_of(node.func.value, held)
        if isinstance(node.func, ast.Name) and node.func.id in ('list', 'tuple', 'enumerate', 'reversed') and node.args:
            return _rows_of(node.args[0], held)
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and len(node.generators) == 1 and not node.generators[0].ifs:
        return _rows_of(node.generators[0].iter, held)
    return None


def _query_per_row(repository: dict, context: dict) -> list:
    """skill.performance_basics: "no query inside a loop over rows (one JOIN or one IN query instead)". A finding is a loop over
    the rows of one SELECT whose body runs another SELECT with a value of the row, itself or in a function this scan can follow."""
    server = _Server(_product(repository))
    reads, out = 0, []
    for path, tree in server.trees.items():
        classes = {id(f): {m.name: m for m in c.body if isinstance(m, ast.FunctionDef)}
                   for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for f in c.body if isinstance(f, ast.FunctionDef)}
        for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            nodes = list(_own_nodes(function))
            reads += sum(1 for n in nodes if _reads_with(n))
            if _ONE_OFF.search(function.name):
                continue                                  # runs once, not for a visitor
            held, methods = _rows_read(function), classes.get(id(function), {})
            for n in nodes:
                if isinstance(n, ast.For):
                    loops, body = [(n.target, n.iter)], n.body
                elif isinstance(n, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                    loops = [(n.generators[0].target, n.generators[0].iter)]
                    body = [n.key, n.value] if isinstance(n, ast.DictComp) else [n.elt]
                else:
                    continue
                outer = _rows_of(loops[0][1], held)
                if not outer or _BOUNDED.search(outer):
                    continue
                inside = [x for b in body for x in _own_nodes(b)]
                if any(isinstance(x, (ast.Break, ast.Return)) for x in inside):
                    continue                              # it stops at the row it looks for
                of_row = _loaded(loops[0][0])
                for x in inside:
                    if isinstance(x, ast.Assign) and _loaded(x.value) & of_row:
                        of_row |= {t.id for t in x.targets if isinstance(t, ast.Name)}
                line = _reads_per_row(server, inside, path, methods, of_row)
                if line:
                    out.append(_finding(
                        'skill.performance_basics', f'{path}:{line}',
                        f'{function.name} ({path}:{n.lineno}) reads rows and runs another SELECT for each one at {path}:{line}: '
                        '200 rows are 201 queries',
                        'read it in the first query with a JOIN and GROUP BY, or in one query with WHERE id IN (...), and match in memory',
                        f'{function.name}{outer}'))
    if not reads:
        raise NotJudged('no SELECT in the Python code of the product')
    return out


def _reads_per_row(server: _Server, nodes: list, path: str, methods: dict, of_row: set) -> int | None:
    for x in sorted((x for x in nodes if isinstance(x, ast.Call)), key=lambda c: c.lineno):
        given = set().union(*(_loaded(a) for a in [*x.args[_reads_with(x) is not None:], *(k.value for k in x.keywords)]), set())
        if not given & of_row:
            continue
        if _reads_with(x):
            if re.search(r'\bFOR\s+UPDATE\b', _reads_with(x), re.I):
                continue                                  # a row locked in its own transaction is on purpose
            return x.lineno
        target = server.callee(x, path, methods)
        if target and any(_reads_with(y) for y in _own_nodes(target[1])):
            return x.lineno
    return None


def _page_code_heavy(repository: dict, context: dict) -> list:
    """skill.performance_basics: "one HTML document with inline CSS/JS under ~150 KB". Pictures and fonts written into the page
    are taken out first: gate G4 (perf_inline_image_weight) weighs a picture."""
    from .skills_runtime import _pages
    pages, out = _pages(_product(repository), context), []
    if not pages:
        raise NotJudged('no page to weigh')
    for path, page in pages.items():
        size = len(_DATA_URI.sub('', page).encode('utf-8'))
        if size > MAX_INLINE_CHARS:
            out.append(_finding('skill.performance_basics', path,
                                f'the page is {size:,} bytes of HTML, CSS and JavaScript before any picture; the limit asked for is {MAX_INLINE_CHARS:,}',
                                'remove code and data the first screen does not use, and fetch long lists after the page opens', path))
    return out


# ------------------------------------------------------------------------------------------- skill.landing_conversion
_TITLE = re.compile(r'<title\b[^>]{0,200}>(.{0,1000}?)</title\s*>', re.I | re.S)      # bounded: a page of opened tags is read once
_NOT_A_TITLE = re.compile(r'(?:document|untitled(?: document)?|new page|home ?page|index(?:\.html)?|title|page title|כותרת|ללא כותרת|מסמך)', re.I)
_SCRIPT_TAG = re.compile(r'<script\b([^>]{0,500})>', re.I)
MAX_TITLE, MAX_DESCRIPTION = 60, 160      # skill.landing_conversion: "<title> under 60 characters, meta description under 160"


def _site_pages(repository: dict, context: dict) -> dict[str, str]:
    """The pages of a website: an approved content-only site, or a page with the contact action by which gate PRO
    (design_minimum) knows a business page and at least two <section> blocks. An app's screen is not judged."""
    from .product_architect import content_only_approved
    from .skill_units.design_minimum.probe import _CONTACT
    from .skills_runtime import _pages
    pages = _pages(_product(repository), context)
    if not content_only_approved(_approved(context)):
        pages = {p: t for p, t in pages.items()
                 if _CONTACT.search(t) and len(re.findall(r'<section\b', t, re.I)) >= 2 and not _PASSWORD_FIELD.search(t)}
    pages = {p: t for p, t in pages.items() if re.search(r'<(?:head|body)\b', t, re.I)}
    if not pages:
        raise NotJudged('not a website: no approved content-only site and no business page')
    return pages


def _structured_data(page: str) -> list[tuple[int, str]]:
    """[(position, text)] of the application/ld+json blocks."""
    low, out, at = page.lower(), [], 0
    while m := _SCRIPT_TAG.search(page, at):
        end = low.find('</script', m.end())
        if end < 0:
            break
        if 'application/ld+json' in m.group(1).lower():
            out.append((m.start(), page[m.end():end]))
        at = end
    return out


def _title_of(page: str) -> str:
    import html
    head = re.split(r'<body\b', page, maxsplit=1, flags=re.I)[0]      # an <svg> in the body has a <title> of its own
    m = _TITLE.search(head)
    return re.sub(r'\s+', ' ', html.unescape(m.group(1))).strip() if m else ''


def _site_without_title(repository: dict, context: dict) -> list:
    """skill.landing_conversion: "a unique <title>". The browser tab, the search result and the WhatsApp preview
    (share_preview writes og:title from it) all show it."""
    out = []
    for path, page in _site_pages(repository, context).items():
        title = _title_of(page)
        if not title or _NOT_A_TITLE.fullmatch(title):
            out.append(_finding('skill.landing_conversion', path,
                                f'the page has no title of its own ({title or "none"}): the tab, the search result and a shared link show nothing',
                                f'write in <head> a <title> with the business name and what it offers, up to {MAX_TITLE} characters', path))
    return out


def _search_result_text(repository: dict, context: dict) -> list:
    """skill.landing_conversion: the title under 60 characters and a meta description under 160. Gate SHARE judges og: tags only."""
    from .skill_units import tags
    out = []
    for path, page in _site_pages(repository, context).items():
        title = _title_of(page)
        said = next((a.get('content', '').strip() for _, t, a in tags(page) if t == 'meta' and a.get('name', '').lower() == 'description'), '')
        wrong = [w for w in (
            len(title) > MAX_TITLE and f'the title is {len(title)} characters and is cut in a search result',
            not said and 'there is no meta description: a search engine picks a sentence by itself',
            len(said) > MAX_DESCRIPTION and f'the meta description is {len(said)} characters and is cut') if w]
        if wrong:
            out.append(_finding('skill.landing_conversion', path, '; '.join(wrong),
                                f'a title up to {MAX_TITLE} characters and a meta description up to {MAX_DESCRIPTION}, in the language of the page', path))
    return out


def _business_data_missing(repository: dict, context: dict) -> list:
    """skill.landing_conversion: "structured data (JSON-LD LocalBusiness) when an address or hours were given"."""
    import json
    from .fact_canon import build_canon
    canon = context.get('canon') or build_canon(_approved(context))
    given = [k for k in ('address', 'hours') if canon.values(k)]
    pages, out, any_data = _site_pages(repository, context), [], False
    for path, page in pages.items():
        for at, text in _structured_data(page):
            any_data = True
            try:
                json.loads(text)
            except ValueError as exc:
                where = path if path.startswith('(') else f'{path}:{page.count(chr(10), 0, at) + 1}'
                out.append(_finding('skill.landing_conversion', where, f'the structured data is not valid JSON ({exc}): it is ignored',
                                    'write the application/ld+json block as valid JSON', text[:200]))
    if not given and not any_data:
        raise NotJudged('no address and no hours were given, and the page has no structured data')
    if given and not any_data:
        out.append(_finding('skill.landing_conversion', next(iter(pages)),
                            f'the customer gave {" and ".join(given)} and the site has no structured data: a map or search result cannot show it',
                            'add one application/ld+json LocalBusiness block with the name, phone, address and hours as given', 'ld+json'))
    return out


UI_STATES = (_message_never_returns, _second_send_open, _data_states_missing)
ERROR_RESILIENCE = (_server_error_exposed, _failed_request_silent, _failed_answer_shown, _request_can_drop)
REQUEST_FIDELITY = (_excluded_sign_in_page, _excluded_sign_in_route, _page_in_another_language, _excluded_integration_on_page)
PERFORMANCE_BASICS = (_query_per_row, _page_code_heavy)
LANDING_CONVERSION = (_site_without_title, _search_result_text, _business_data_missing)
