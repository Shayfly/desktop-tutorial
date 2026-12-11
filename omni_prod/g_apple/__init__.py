"""G-APPLE: the design gate (the owner, 2026-11-17).

"A page that could be any business" is what the other gates cannot see: each checks one thing that is wrong. This one
holds the page to a design contract locked before any code is written, and to a list of things a careful designer
never ships.

  contract.py    the locked design contract, from the approved brief: type scale, 8-grid, semantic palette with
                 computed contrast, two weights, one radius, motion tokens
  static.py      the page against the contract and the refusal list (deterministic)
  render.py      the page as laid out at 390 / 768 / 1440 / 320: sideways scroll, cut text, controls under 44 px,
                 off-grid spacing, line length, the 30/60-character string test (deterministic, in the sandbox browser)
  reviewers.py   two separate vision reviewers -- typography/layout and brand/category -- findings with a selector and
                 a severity; P0 blocks; a reviewer never touches code

It is installed LAST, right before the build, and it is a new gate: it enters at warn (gate.CALIBRATING). In warn every
finding goes to the log and the build evidence (`g_apple`) and nothing blocks. In block a static or render finding, or
a reviewer's P0, fails the build with what is wrong and where.

Without an approved brief there is no contract to lock (a raw request): the gate says NOT_RUN with that reason.

A brief whose customer stated fewer than four colours has no four-colour palette on its Design line, so the gate said
NOT_RUN for it too -- and the page of exactly the customer who said least about design was never judged (the owner's
build "גלידה של מאיה", 2026-11-30). OMNI_APPLE_COMPLETION = off | on (default off: as it was; any other value raises).
On, the palette is completed deterministically, with no model: on the content route the gate holds the contract the
page was rendered with (site_content.render.render_contract already completes it); on any other route the same
completion is made here -- the colours the customer stated keep their roles, the rest come from the business
category's catalogue palette -- and the contract is carried to the generator like any other. The evidence says where
the contract came from (`contract_source`). What it costs: the gate then runs on those builds as on every other build
(four sandbox browser runs and two vision review calls, inside the build's own budget), which is why it is a flag.
"""
from __future__ import annotations

import logging

from . import contract as C
from . import render as R
from . import reviewers as V
from . import static as S

GATE = 'APPLE'
ACCEPTANCE_ID = 'gate-APPLE'
COMPLETION_FLAG = 'OMNI_APPLE_COMPLETION'
COMPLETION_MODES = ('off', 'on')
BRIEF_MARK = '--- Approved project brief'
_LOG = logging.getLogger(__name__)


def completion_mode() -> str:
    """OMNI_APPLE_COMPLETION: off | on. Any other value raises; never a silent default."""
    import os
    value = os.environ.get(COMPLETION_FLAG, 'off').strip().lower()
    if value not in COMPLETION_MODES:
        raise ValueError(f'{COMPLETION_FLAG} must be one of {COMPLETION_MODES}, not {value!r}')
    return value


def completed_contract(core, prompt: str) -> tuple[dict, str]:
    """(contract, source) for an approved brief whose Design line has no four-colour palette. On the content route: the
    contract the route locked and renders with. Otherwise the route's own completion (site_content.render.
    render_contract) from the business category's catalogue palette: a stated colour keeps its role, a description word
    picks the palette's declared dark or light variant, and nothing is invented. A raw request (no approved brief)
    raises ContractError: there is nothing a customer approved to complete."""
    from ..site_content import ROUTE
    route = getattr(core, 'site_route', None)
    if getattr(route, 'route', None) == ROUTE and isinstance(getattr(route, 'contract', None), dict):
        return route.contract, f'content route: {route.contract_source}'
    if BRIEF_MARK not in (prompt or ''):
        raise C.ContractError('a raw request has no approved brief to complete a palette for')
    from .. import vertical_palettes as VP
    from ..site_content import facts as Fx
    from ..site_content.render import render_contract
    who = VP.identify(Fx.request_text(prompt))
    palette, colours = VP.palette_for(who['palette_category'])
    try:
        contract, source = render_contract(prompt, colours, variants=VP.variants_for(palette))
    except ValueError as exc:                    # ContractError is a ValueError; so is a colour answer with no variant
        raise C.ContractError(f'the palette cannot be completed from the {palette} palette: {exc}') from exc
    return contract, f'completed: {source} (palette {palette}, category {who["palette_category"]}, {who["found"]})'


class AppleGateExecutor:
    def __init__(self, inner, contract: dict | None, mode: str, *, gateway=None, business: str = '', not_run: str = '',
                 contract_source: str | None = None):
        self._inner, self.contract, self.mode = inner, contract, mode
        self.gateway, self.business, self.not_run = gateway, business, not_run
        self.contract_source = contract_source           # None: the brief's own contract (as before the field existed)
        self.last_apple = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure, ExecutionReport
        report = self._inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report                       # a page that fails earlier checks is not yet a page to judge
        if self.contract is None:
            self.last_apple = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': self.not_run}
            _LOG.warning('APPLE_NOT_RUN mode=%s reason=%s', self.mode, self.not_run)
            return report
        result = self.check(repository)
        if self.contract_source is not None:
            result['contract_source'] = self.contract_source
        self.last_apple = result
        blocking = result['static'] + result['render'] + [
            {'code': f"REVIEW_{r['reviewer']}", 'where': f['selector'], 'why': f['problem']}
            for r in result['reviewers'] if r['status'] == 'REVIEWED' for f in r['findings'] if f['severity'] == 'P0']
        _LOG.info('APPLE mode=%s status=%s static=%d render=%d p0=%s not_run=%s', self.mode, result['status'],
                  len(result['static']), len(result['render']),
                  {r['reviewer']: r.get('p0') for r in result['reviewers']}, result['not_run'])
        if self.mode != 'block' or not blocking:
            return report
        failures = tuple(AcceptanceFailure(ACCEPTANCE_ID, (
            f"{f['code']} at {f.get('where') or f.get('selector') or 'the page'}"
            + (f" ({f['width']} px wide)" if f.get('width') else '') + f": {f['why']}")) for f in blocking[:12])
        return ExecutionReport(False, tuple(report.failures) + failures, report.build_log)

    def check(self, repository: dict) -> dict:
        from ..skill_units.gate import pages, served_copy
        not_run: list[str] = []
        rendered = getattr(self._inner, 'last_pages', None)
        found = served_copy(pages(repository), rendered if isinstance(rendered, dict) else None)
        static = [{**f, 'page': path} for path, html in found for f in S.check(html, self.contract)]
        if not found:
            not_run.append('static: no HTML page in the repository')
        render: list[dict] = []
        run = getattr(self._inner, '_run', None)
        if not callable(run):
            not_run.append('render: no sandbox to open the page in')
        else:
            from ..sandbox_script import staged_script
            for width in R.WIDTHS:                           # bounded: four widths
                try:
                    staged, argv = staged_script(repository, 'apple_render', R.PROBE, str(width))
                    measured = R.parse(run(staged, argv, f'apple-{width}', profile='browser').get('stdout', ''))
                except Exception as exc:
                    from ..verification_verdict import reraise_control
                    reraise_control(exc)
                    measured, why = None, f'{type(exc).__name__}: {exc}'[:160]
                else:
                    why = 'no measurement printed'
                if measured is None:
                    not_run.append(f'render {width}: {why}')
                    continue
                render.extend(R.findings(measured))
        shots = getattr(self._inner, 'last_shots', None)
        shots = shots if isinstance(shots, dict) else {}
        # OMNI_REVIEW_FULL_PAGE=on: visual QA's whole-page pictures of every page of the site, in place of the two first screens
        full = getattr(self._inner, 'last_full_shots', None)
        full = full if isinstance(full, list) and full else None
        reviews = [V.review(self.gateway, name, shots, business=self.business, **({'full': full} if full else {}))
                   for name in V.REVIEWERS]
        not_run += [f"{r['reviewer']}: {r['reason']}" for r in reviews if r['status'] == 'NOT_RUN']
        p0 = sum(r.get('p0', 0) for r in reviews if r['status'] == 'REVIEWED')
        status = 'fail' if (static or render or p0) else ('NOT_RUN' if not_run else 'pass')
        return {'status': status, 'mode': self.mode, 'contract': self.contract['fingerprint'], 'static': static,
                'render': render, 'reviewers': reviews, 'not_run': not_run}


CONTRACT_REQUIREMENT = 'DESIGN-CONTRACT'


def with_contract(spec, contract: dict):
    """The spec the generator builds from, with the design contract in it AS WRITTEN (deterministic, no model call).

    Rehearsal 44043708644 (the butcher, 2026-11-17): the contract was only appended to the prompt. The prompt goes to
    the architect, which writes the spec in its own words, and the generator gets the spec and nothing else. The page
    came back with its own :root (CONTRACT_MISSING, raw colours, a third weight, emoji icons): the generator had never
    seen the block it was checked against. A summary of a contract is not the contract.

    The requirement is mandatory, so it has an acceptance criterion a sandbox test can check over HTTP: the served
    page carries the contract's primary colour token as the contract writes it."""
    from ..product_spec import ProductSpec
    data = spec.to_dict()
    if any(r['id'] == CONTRACT_REQUIREMENT for r in data['requirements']):
        return spec
    data['requirements'].append({'id': CONTRACT_REQUIREMENT, 'text': C.rules(contract), 'kind': 'quality',
                                 'mandatory': True})
    token = f"--color-primary: {contract['tokens']['--color-primary']}"
    data['acceptance'].append({
        'id': CONTRACT_REQUIREMENT, 'requirement_id': CONTRACT_REQUIREMENT,
        'text': f'GET / returns 200 and its HTML contains the text "{token}" (the :root block of design contract '
                f"{contract['fingerprint']}, inside the page's <style>)."})
    return ProductSpec.from_dict(data)


class ContractArchitect:
    """Wraps the engine's architect: every spec it returns carries the design contract as written."""

    def __init__(self, inner, contract: dict):
        self._inner, self.contract = inner, contract

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        return with_contract(self._inner.create_spec(prompt, *args, **kwargs), self.contract)


def relock(core, contract: dict, source: str) -> bool:
    """Lock a NEW design contract on a build that already has one: the website crew's art director writes the design
    brief at the start of the content route's generation, so the contract the build locked from the approved brief's
    Design line (install(), above) is replaced by the one the brief compiles to (site_content.design_brief.
    compile_contract; `source` names it). One place changes the contract everything reads: the core's own, the gate that
    judges the page against it, and the architect that carries it into any spec written from now on. The spec the engine
    already holds keeps the old primary token in the TEXT of its DESIGN-CONTRACT criterion; the criterion is checked by the
    fixed test of the generated repository, which reads the new contract (site_content.render.facts_json), so the check
    is on the contract the page was rendered with. Returns False, touching nothing, when this build locked no contract
    and has no gate (OMNI_GATE_APPLE=off): there is then nothing to replace."""
    gate = getattr(core, 'apple_gate', None)
    if not isinstance(gate, AppleGateExecutor) and getattr(core, 'design_contract', None) is None:
        return False
    core.design_contract = contract
    core.design_contract_source = source
    if isinstance(gate, AppleGateExecutor):
        gate.contract, gate.contract_source, gate.not_run = contract, source, ''
    architect = getattr(core, 'architect', None)
    if isinstance(architect, ContractArchitect):
        architect.contract = contract
    _LOG.info('APPLE_CONTRACT_RELOCKED contract=%s source=%s', contract['fingerprint'], source)
    return True


def _route_contract(core, contract: dict) -> dict:
    """The contract the gate holds. On the content route whose contract was locked from this same brief (source
    'brief'), it is the route's: the brief's colours with the route's font pair (warehouse 126) -- the page is checked
    against the contract it was rendered with. Any other token that differs is a platform defect and raises."""
    from ..site_content import ROUTE
    route = getattr(core, 'site_route', None)
    if getattr(route, 'route', None) != ROUTE or getattr(route, 'contract_source', None) != 'brief':
        return contract
    held = route.contract
    differ = sorted(k for k in set(held['tokens']) | set(contract['tokens'])
                    if not k.startswith('--font-') and held['tokens'].get(k) != contract['tokens'].get(k))
    if differ:
        raise ValueError(f"the content route's contract {held['fingerprint']} and the brief's {contract['fingerprint']} "
                         f'differ in {differ}')
    return held


NOT_APPLICABLE = 'not_applicable'


def install(engine, *, prompt: str, gateway=None, applicable: bool = True) -> str:
    """Lock the contract, give it to the generator, and install the gate in its mode. Returns the prompt the engine
    builds from. Installed last, right before the build.

    `applicable=False` (a canvas game: the contract is a web page's tokens, its criterion asks the served page for
    `--color-primary`) installs nothing, and says so: the gate's mode in the evidence is `not_applicable`. bld_9f402362: the
    criterion was added to the game's spec, no game check traces it, and the quality gate held the build at 66% traceability."""
    from ..skill_units import gate as G
    core = getattr(engine, 'core', engine)
    mode = G.mode(GATE) if applicable else NOT_APPLICABLE       # a bad OMNI_GATE_APPLE still raises on an applicable build
    modes = dict(getattr(core, 'gate_modes', None) or {})
    modes[GATE] = mode
    core.gate_modes = modes
    if not applicable:
        _LOG.info('GATE_NOT_APPLICABLE gate=%s: the design contract is a web page\'s; this build is not one', GATE)
        return prompt
    if mode == 'off':
        _LOG.warning('GATE_OFF gate=%s (OMNI_GATE_%s): this build is NOT checked by %s', GATE, GATE, GATE)
        return prompt
    completion = completion_mode()               # a bad value raises before the engine is touched
    source = None
    try:
        contract, why = C.build(prompt), ''
    except C.ContractError as exc:
        contract, why = None, f'no design contract: {exc}'
        if completion == 'on':
            try:
                contract, source = completed_contract(core, prompt)
                why = ''
            except C.ContractError as second:
                why = f'{why}; and it cannot be completed: {second}'
            else:
                _LOG.info('APPLE_CONTRACT_COMPLETED contract=%s source=%s brief=%s', contract['fingerprint'], source, exc)
    if contract is not None and source is None:
        contract = _route_contract(core, contract)
    core.design_contract = contract
    core.design_contract_source = source
    business = (prompt or '').split('--- Approved project brief')[0].strip()
    core.executor = core.apple_gate = AppleGateExecutor(core.executor, contract, mode, gateway=gateway,
                                                         business=business, not_run=why, contract_source=source)
    carried = False
    if contract:
        for holder in (core, engine):                    # the architect the build calls (autonomous_core._build)
            architect = getattr(holder, 'architect', None)
            if architect is not None and not isinstance(architect, ContractArchitect):
                holder.architect = ContractArchitect(architect, contract)
            carried = carried or isinstance(getattr(holder, 'architect', None), ContractArchitect)
        if not carried:                                  # said, never silent: the generator will not see the contract
            _LOG.warning('APPLE_CONTRACT_NOT_CARRIED the engine has no architect to carry design contract %s',
                         contract['fingerprint'])
    core.design_contract_carried = carried
    _LOG.info('GATE_ON gate=%s mode=%s contract=%s carried=%s', GATE, mode,
              contract['fingerprint'] if contract else 'NONE', carried)
    return prompt + '\n\n' + C.rules(contract) if contract else prompt


def report(engine) -> dict:
    core = getattr(engine, 'core', engine)
    modes = getattr(core, 'gate_modes', None)
    gate = getattr(core, 'apple_gate', None)
    contract = getattr(core, 'design_contract', None)
    source = getattr(core, 'design_contract_source', None)
    return {'gate': GATE, 'mode': modes.get(GATE) if isinstance(modes, dict) else None,
            'contract': {k: contract[k] for k in ('fingerprint', 'tokens', 'contrast', 'dropped')} if isinstance(contract, dict) else None,
            # only when the palette was completed (OMNI_APPLE_COMPLETION=on): where the contract came from
            **({'contract_source': source} if isinstance(source, str) else {}),
            'carried': getattr(core, 'design_contract_carried', None),      # the generator got the contract as written
            'last': gate.last_apple if isinstance(gate, AppleGateExecutor) else None}
