#!/usr/bin/env python3
"""Blind design test: which model designs best? (the owner, chat 2026-12-14: "מבחן עיוור כן, צא לדרך").

The SAME brief (the owner's "קמח וחמאה", tests/fixtures/image_subject_bld_85c75f5d.json) goes to the website crew's ART
DIRECTOR once per contestant model; everything after the director runs on ONE fixed model for all three, so only the
designer varies. Each page is screenshotted at desktop 1440 and mobile 390 under a random label A/B/C; which model is
behind which label is sealed until the owner has picked.

The pipeline is the website crew's own code, unchanged (omni_prod/site_content):
  art director    site_content.art_director.ArtDirector (library profile)          the CONTESTANT model
  copywriter      site_content.agents.ContentAgent / ContentRepairAgent            FIXED_MODEL
  page developer  site_content.page_developer.PageDeveloper (no page reviewer)     FIXED_MODEL
  orchestration   site_content.agents.ContentSiteGenerator.generate                (the crew's loop, its corrections and
                                                                                    its pre-sandbox gates)
What this harness does that production does not, said here and in every run's output:
  * THE ROUTE IS FORCED. Production sends this brief to the code builder (decide(): the request is an app, not a
    content-only site). The harness builds the section library's route from site_content.direction() -- the same
    function decide() reads the look from -- and skips decide()'s route gates, so the library draws ONE page for the
    business. Approved windows are not rendered (windows=()) and there is one page (no site plan).
  * NO PICTURES. No image is generated or uploaded; every label renders without one (identical for all three).
  * THE MODEL IS PINNED, NOT ROUTED. Each role calls ONE catalog endpoint through model_gateway.OpenAICompatibleGateway:
    no router, so no escalation and no fallback to another model is possible, and production routing, flags and policy
    (task_policy, the catalog, routed_gateway) are untouched. Retries: none. Continuations of a cut answer: none
    (continuation_bound 0), so one call is exactly one provider request. After every call the model the provider says it
    served is compared with the pinned one (served_matches); any other answer -- or none -- marks the label INVALID, loudly,
    and stops it.
  * MONEY. TOTAL_CAP_USD (12.00, the owner's approved cap on ACTUAL spend) is a constant: only a change to this file, in the
    owner-reviewed PR, raises it; no environment variable or flag sets it (any BLIND_DESIGN_TEST_* variable is an error,
    a cap above the constant is an error). Before EVERY paid call the Ledger adds the spend so far (the provider's own
    usage of every earlier call, priced from the catalog by metered_cost; a call that reported no usage counts its full
    worst case, never 0) to that call's worst case (max output tokens x output price + the role's input-byte bound x input price) and
    refuses to send the call when the sum is above the cap: the run is then STOPPED, loudly (CAP_EXCEEDED, the exit code,
    spent and limit in summary.json; the per-call worst case only in the sealed ledger). A failed call counts what it cost. The spend is persisted before a call
    is sent and after it is settled (sealed/spend-ledger.json: a per-call worst case or a pending reservation is a price of the contestant's model, so the ledger is never public), so a restart reads it and does not reset it; a call that was
    sent and never settled counts as its worst case. plan() still prices every role's worst case from the catalog and prints
    it; that total is information (it is above the cap on purpose), the stop is per call. A call whose request is bigger
    than its role's input bound, asks more output than its role's bound, or is past its role's call count is refused
    before it is sent.
  * BLINDING. Labels are a random permutation (secrets.SystemRandom). The mapping, with a random nonce, is written only
    to <out>/sealed/mapping.json; its sha256 is printed and written to <out>/public/commitment.txt. Everything that could
    name a model (per-call records, per-label cost, the omni_prod log, error details) goes to <out>/sealed/; stdout and
    <out>/public/ carry labels, statuses, the run's total cost and the screenshots only. Logging is routed to
    <out>/sealed/run.log before the first call.
  * REDACTION. Every line written to stdout or a file passes through secret_redaction.redact and has every loaded key value
    replaced (scrub).

Usage:
  python scripts/blind_design_test.py --mode dry-run          no call, no key needed: the plan and the cap check
  python scripts/blind_design_test.py --mode run --out DIR    the paid run (the workflow blind-design-test.yml, main only)
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import logging
import os
import pathlib
import re
import secrets
import sys
import time
from decimal import ROUND_UP, Decimal

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from omni_prod.secret_redaction import redact  # noqa: E402

TITLE = 'blind-design-test'
FIXTURE = ROOT / 'tests' / 'fixtures' / 'image_subject_bld_85c75f5d.json'
CATALOG = ROOT / 'infra' / 'worker-host' / 'model-catalog.json'
# The contestants (catalog endpoint names). Gemini: the one Gemini text endpoint the catalog enables with a measured
# quality (85); the gemini-4-* entries are disabled and unmeasured (catalog _activation_status PENDING_LIVE_VERIFICATION).
CONTESTANTS = (('claude', 'anthropic-claude-opus-5-5'), ('chatgpt', 'openai-gpt-6-1-sol'), ('gemini', 'gemini-3-8-flash'))
# The model every label shares after the director: the code station's first model (task_policy.CODE_STATION), the one
# production's page developer and copywriter calls ('codegen' / 'repair') are routed to first.
FIXED_MODEL = 'anthropic-claude-sonnet-5-5'
LABELS = ('A', 'B', 'C')
TOTAL_CAP_USD = Decimal('12.00')   # the owner's cap on ACTUAL spend (2026-12-14); a code change in the reviewed PR is the only way up
# The largest request (system + user, UTF-8 bytes) each role may send; a byte bounds a token from above (every token
# covers at least one byte), so these are the input side of the worst case. Enforced per call (InputTooLarge).
INPUT_BYTES = {'art_director': 96_000, 'copywriter': 160_000, 'developer': 96_000}
ROLES = ('art_director', 'copywriter', 'developer')
VIEWPORTS = (('desktop', 1440, 900), ('mobile', 390, 844))
KEY_ENVS = ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY')
MODES = ('dry-run', 'run')


class HarnessError(Exception):
    """A named failure of the harness: `name` is printed, the details are sealed."""

    def __init__(self, name: str, detail: str) -> None:
        super().__init__(f'{name}: {detail}')
        self.name, self.detail = name, detail


class CapExceeded(HarnessError):
    def __init__(self, detail: str, spent: Decimal | None = None, limit: Decimal | None = None) -> None:
        super().__init__('CAP_EXCEEDED', detail)
        self.spent, self.limit = spent, limit


class PinnedModelSubstituted(HarnessError):
    def __init__(self, detail: str) -> None:
        super().__init__('PINNED_MODEL_SUBSTITUTED', detail)


class RoleBoundExceeded(HarnessError):
    def __init__(self, detail: str) -> None:
        super().__init__('ROLE_BOUND_EXCEEDED', detail)


# ---- redaction ----------------------------------------------------------------------------------------------------
def scrub(text, env=None) -> str:
    """The redaction layer, and every key value loaded from `env` replaced wherever it appears."""
    out = redact(str(text))
    for name in KEY_ENVS:
        value = ((env if env is not None else os.environ).get(name) or '').strip()
        if len(value) >= 8:
            out = out.replace(value, '[REDACTED]')
    return out


# ---- the catalog --------------------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Pin:
    name: str                  # catalog endpoint name
    model: str                 # provider model id
    option: object             # model_router.ModelOption (prices)
    max_output_tokens: int
    endpoint: object | None    # model_gateway.ModelEndpoint, None without a key


def pins(env) -> dict[str, Pin]:
    """Every endpoint the test calls, from the repository catalog with the run's keys. A name the catalog lacks, a model
    whose price is unknown, or a model governance does not let route raises; a missing key leaves endpoint None (a dry run
    needs none; run() refuses it). A stage_only entry (Opus) is called through its stage endpoint, as the owner's stage
    plan calls it; a disabled entry that is not stage_only is refused."""
    from omni_prod.model_catalog import parse_model_catalog
    raw = CATALOG.read_text(encoding='utf-8')
    items = {i['name']: i for i in json.loads(raw)}
    parsed = {}
    for cm in parse_model_catalog(raw, env):
        name = (cm.endpoint or cm.stage_endpoint).name if (cm.endpoint or cm.stage_endpoint) else None
        parsed[name or cm.option.model] = cm
    out = {}
    for name in [n for _, n in CONTESTANTS] + [FIXED_MODEL]:
        if name not in items:
            raise HarnessError('CATALOG', f'{name} is not in {CATALOG.name}')
        item = items[name]
        cm = parsed.get(name) or parsed.get(item['model'])
        if cm is None:
            raise HarnessError('CATALOG', f'{name} was not parsed from the catalog')
        if not getattr(cm.option, 'price_known', True):
            raise HarnessError('CATALOG', f'{name}: no known price, the cap cannot be computed')
        if item.get('enabled') is False and not item.get('stage_only'):
            raise HarnessError('CATALOG', f'{name} is disabled in the catalog')
        endpoint = cm.endpoint or cm.stage_endpoint
        if endpoint is None and (env.get(item['api_key_env']) or '').strip():
            raise HarnessError('CATALOG', f'{name}: governance does not let this model route ({cm.status})')
        out[name] = Pin(name=name, model=item['model'], option=cm.option, max_output_tokens=cm.max_output_tokens,
                        endpoint=endpoint)
    return out


# ---- the plan and the cap ----------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class RolePlan:
    role: str
    model: str                 # catalog endpoint name
    max_calls: int
    max_tokens: int
    input_bytes: int
    input_per_million: Decimal
    output_per_million: Decimal

    def call_worst_usd(self) -> Decimal:
        return (Decimal(self.max_tokens) * self.output_per_million
                + Decimal(self.input_bytes) * self.input_per_million) / Decimal(1_000_000)

    def worst_usd(self) -> Decimal:
        return self.max_calls * self.call_worst_usd()


def role_plans(pinned: dict[str, Pin]) -> dict[str, list[RolePlan]]:
    """{contestant: [RolePlan per role]}. Calls and output caps are read from the crew's own constants and from
    output_maximum() on the very gateway the copywriter is given, never copied."""
    from omni_prod.site_content import agents as A
    from omni_prod.site_content import art_director as AD
    from omni_prod.site_content import page_developer as PD
    fixed = pinned[FIXED_MODEL]
    copy_tokens = A.output_maximum(PinnedGateway(fixed, role='copywriter', ledger=None, plan=None))

    def plan(role, pin, calls, tokens):
        return RolePlan(role, pin.name, calls, tokens, INPUT_BYTES[role], pin.option.input_per_million,
                        pin.option.output_per_million)
    out = {}
    for who, name in CONTESTANTS:
        out[who] = [plan('art_director', pinned[name], 1 + AD.MAX_CORRECTIONS, AD.MAX_TOKENS),
                    # the content document and its corrections / copy rewrites: generate() spends at most MAX_CORRECTIONS
                    plan('copywriter', fixed, 1 + A.MAX_CORRECTIONS, copy_tokens),
                    # the developer's own ceiling per build (no reviewer, so no review allowance)
                    plan('developer', fixed, PD.MAX_CALLS, max(PD.STYLE_MAX_TOKENS, PD.REVISE_MAX_TOKENS))]
    return out


def worst_case(plans: dict[str, list[RolePlan]]) -> Decimal:
    return sum((p.worst_usd() for ps in plans.values() for p in ps), Decimal('0'))


def usd(value: Decimal) -> str:
    return '$' + str(Decimal(value).quantize(Decimal('0.0001'), rounding=ROUND_UP))


LEDGER_SCHEMA = '148ai.blind_design_test.spend/1'


def valid_cap(cap) -> Decimal:
    """The cap a Ledger may carry: a finite Decimal above 0 and not above TOTAL_CAP_USD. Anything else is an error, never a
    default (a larger cap cannot be built here; a smaller one is for tests)."""
    if not isinstance(cap, Decimal) or not cap.is_finite() or cap <= 0 or cap > TOTAL_CAP_USD:
        raise HarnessError('BAD_CAP', f'cap {cap!r} is not a Decimal in (0, {TOTAL_CAP_USD}]')
    return cap


class Ledger:
    """Money of one run. Before every call: spent (actual, settled) + reserved + this call's worst case must not pass the cap,
    else CapExceeded and the call is not sent. A call is settled at its metered cost (at its reservation when the provider
    reported no usage: never a silent zero). With a `path` the state survives a restart: it is written before a call is sent
    (pending = the reservation) and after it is settled; a pending reservation found at load was sent and never settled, so it
    counts as spent at its worst case."""

    def __init__(self, cap: Decimal = TOTAL_CAP_USD, path: pathlib.Path | None = None) -> None:
        self.cap = valid_cap(cap)
        self.spent, self.reserved, self.calls = Decimal('0'), Decimal('0'), 0
        self.stopped: dict | None = None
        self.last_stop: dict | None = None
        self.recovered = Decimal('0')
        self.path = pathlib.Path(path) if path is not None else None
        if self.path is not None and self.path.exists():
            self._load()
        else:
            self._write()                     # a run with no paid call still leaves a ledger the next run can restore

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data['schema'] != LEDGER_SCHEMA:
                raise ValueError('schema')
            spent, pending = Decimal(data['spent_usd']), Decimal(data['pending_usd'])
            calls = int(data['calls'])
            if not (spent.is_finite() and pending.is_finite()) or spent < 0 or pending < 0 or calls < 0:
                raise ValueError('value')
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
            raise HarnessError('LEDGER_UNREADABLE', f'{self.path.name}: {type(exc).__name__}; nothing is called') from exc
        self.spent, self.calls, self.recovered = spent + pending, calls, pending
        self.last_stop = data.get('stopped')      # evidence of an earlier stop; this session starts running
        self._write()

    def _write(self) -> None:
        if self.path is None:
            return
        state = {'schema': LEDGER_SCHEMA, 'cap_usd': str(self.cap), 'spent_usd': str(self.spent),
                 'pending_usd': str(self.reserved), 'calls': self.calls, 'stopped': self.stopped or self.last_stop}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(state, indent=1))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self.path)

    def reserve(self, amount: Decimal) -> Decimal:
        if self.spent + self.reserved + amount > self.cap:
            detail = (f'a call whose worst case is {usd(amount)} would pass the cap {usd(self.cap)} '
                      f'(spent {usd(self.spent)}, reserved {usd(self.reserved)})')
            self.stopped = {'error': 'CAP_EXCEEDED', 'spent_usd': str(self.spent), 'limit_usd': str(self.cap),
                            'call_worst_usd': str(amount)}   # sealed only: for the art director it is a price fingerprint
            self._write()
            raise CapExceeded(detail, spent=self.spent, limit=self.cap)
        self.reserved += amount
        self.calls += 1
        self._write()
        return amount

    def settle(self, reserved: Decimal, actual: Decimal | None) -> Decimal:
        self.reserved -= reserved
        charged = reserved if actual is None else Decimal(actual)
        self.spent += charged
        self._write()
        return charged


# ---- the pin -----------------------------------------------------------------------------------------------------
_SNAPSHOT = r'-(?:\d{8}|\d{4}-\d{2}-\d{2})'


def served_matches(pinned_model: str, served: str | None) -> bool:
    """True only when the provider says it served the pinned model: the same id, the id under Google's `models/` prefix, or
    the id with a dated snapshot suffix (-20261201 or -2026-12-01). None (not reported) is False: unverifiable is not a
    pass."""
    if not isinstance(served, str) or not served.strip():
        return False
    s = served.strip()
    if s.startswith('models/'):
        s = s[len('models/'):]
    return s == pinned_model or re.fullmatch(re.escape(pinned_model) + _SNAPSHOT, s) is not None


class PinnedGateway:
    """One role on one catalog endpoint. It has no `accepts_task_tag`, so the crew's _complete sends it only system, user
    and max_tokens and runs the shape guard itself. Every call: role bounds, reservation, ONE provider request, the
    served-model check, settlement, one record (model, tokens, cost, latency, retries 0, escalations 0)."""

    def __init__(self, pin: Pin, *, role: str, ledger: Ledger | None, plan: RolePlan | None, urlopen=None):
        if role not in ROLES:
            raise ValueError(f'role must be one of {ROLES}, not {role!r}')
        self.pin, self.role, self.ledger, self.plan = pin, role, ledger, plan
        self.ranked = (pin,)                  # site_content.agents.output_maximum reads the model's own maximum here
        self.records: list[dict] = []
        self.calls = 0
        self._urlopen = urlopen

    def _inner(self):
        from omni_prod.model_gateway import OpenAICompatibleGateway
        if self.pin.endpoint is None:
            raise HarnessError('NO_KEY', f'{self.role}: the endpoint has no key in this run')
        gw = OpenAICompatibleGateway(self.pin.endpoint, **({'urlopen': self._urlopen} if self._urlopen else {}))
        gw.continuation_bound = 0             # one call is one provider request
        return gw

    def complete_json(self, *, system: str, user: str, max_tokens: int = 4096, **kwargs) -> dict:
        from omni_prod.attempt_ledger import metered_cost
        if kwargs:
            raise HarnessError('UNEXPECTED_ARGUMENT', f'{self.role}: {sorted(kwargs)}')
        if self.plan is None or self.ledger is None:
            raise HarnessError('NOT_ARMED', f'{self.role}: no plan or ledger: no call is made')
        size = len((system or '').encode('utf-8')) + len((user or '').encode('utf-8'))
        if self.calls >= self.plan.max_calls:
            raise RoleBoundExceeded(f'{self.role}: call {self.calls + 1} is past the planned {self.plan.max_calls}')
        if max_tokens > self.plan.max_tokens:
            raise RoleBoundExceeded(f'{self.role}: {max_tokens} output tokens asked, planned {self.plan.max_tokens}')
        if size > self.plan.input_bytes:
            raise RoleBoundExceeded(f'{self.role}: a request of {size} bytes, planned {self.plan.input_bytes}')
        reserved = self.ledger.reserve(self.plan.call_worst_usd())
        self.calls += 1
        inner = self._inner()
        record = {'role': self.role, 'call': self.calls, 'pinned': self.pin.name, 'pinned_model': self.pin.model,
                  'max_tokens': max_tokens, 'request_bytes': size, 'retries': 0, 'escalations': 0}
        started = time.monotonic()
        error = None
        try:
            return inner.complete_json(system=system, user=user, max_tokens=max_tokens)
        except Exception as exc:
            error = exc
            raise
        finally:
            usage = inner.last_usage
            tokens_in = getattr(usage, 'input_tokens', None)
            tokens_out = getattr(usage, 'output_tokens', None)
            actual = metered_cost(self.pin.option, tokens_in, tokens_out, usage=usage)
            charged = self.ledger.settle(reserved, actual)
            served = inner.last_response_model
            record.update(served_model=served, input_tokens=tokens_in, output_tokens=tokens_out,
                          cost_usd=str(charged), cost_metered=actual is not None,
                          latency_s=round(time.monotonic() - started, 3),
                          finish_reason=getattr(inner, 'last_finish_reason', None),
                          error=None if error is None else scrub(f'{type(error).__name__}: {error}')[:500])
            self.records.append(record)
            # a provider that answered (usage or a model id came back) must have answered as the pinned model
            answered = usage is not None or served is not None
            if answered and not served_matches(self.pin.model, served):
                record['substituted'] = True
                raise PinnedModelSubstituted(f'{self.role}: pinned {self.pin.model}, the provider served {served!r}')


# ---- blinding ----------------------------------------------------------------------------------------------------
def blind(rng=None) -> tuple[dict, bytes, str]:
    """(mapping {label: {contestant, endpoint}}, the sealed file's bytes, its sha256). A random permutation; the nonce
    keeps the six possible mappings from being found by hashing each of them."""
    rng = rng or secrets.SystemRandom()
    order = list(CONTESTANTS)
    rng.shuffle(order)
    mapping = {label: {'contestant': who, 'endpoint': name} for label, (who, name) in zip(LABELS, order)}
    sealed = json.dumps({'schema': '148ai.blind_design_test.mapping/1', 'nonce': secrets.token_hex(32),
                         'mapping': mapping}, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return mapping, sealed, hashlib.sha256(sealed).hexdigest()


def verify_commitment(sealed: bytes, digest: str) -> dict:
    """The mapping of a sealed file, after checking it is the file the commitment names."""
    if hashlib.sha256(sealed).hexdigest() != digest:
        raise HarnessError('COMMITMENT', 'the sealed file is not the one the commitment names')
    return json.loads(sealed.decode('utf-8'))['mapping']


# ---- the brief and the forced route ------------------------------------------------------------------------------
def load_prompt() -> str:
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    prompt = data['prompt']
    if hashlib.sha256(prompt.encode('utf-8')).hexdigest() != data['prompt_sha256']:
        raise HarnessError('FIXTURE', 'the brief is not the one its prompt_sha256 names')
    return prompt


def production_route_reason(prompt: str) -> str:
    """Why production does not take the library route for this brief: the first of decide()'s own gates."""
    from omni_prod.product_architect import content_only_approved
    return 'library' if content_only_approved(prompt) else 'code builder (decide: not_content_only)'


def forced_route(prompt: str, year: str):
    """The section library's route for the brief, built from site_content.direction() as decide() builds it, with decide's
    route gates skipped (see the module docstring)."""
    from omni_prod.site_content import ROUTE, Route, _placement, direction
    d = direction(prompt, lang='he')
    if d.reason:
        raise HarnessError('NO_LIBRARY_DIRECTION', d.reason)
    return Route(ROUTE, 'forced by the blind design test (production: code builder)', prompt=prompt, palette=d.palette,
                 palette_entry=d.entry, direction=d.entry['direction'], voice=d.entry['voice'], contract=d.contract,
                 contract_fp=d.contract['fingerprint'], contract_source=d.contract_source,
                 canon_hash=d.sheet.canon_hash, order=d.order, outline_titles=d.titles,
                 title=d.sheet.name or 'אתר תדמית', year=year, windows=(), script=d.script, font_pair=d.pair['id'],
                 placement=_placement(d.entry, prompt), site_kind=None, site_why=None, **d.domain_kw)


def director_payload_bytes(prompt: str, year: str) -> int:
    """The size of the art director's first request, computed with the real payload builder (the dry run's evidence that
    INPUT_BYTES['art_director'] holds it)."""
    from omni_prod.site_content import art_director as AD
    from omni_prod.site_content import design_brief as DB  # noqa: F401
    from omni_prod.site_content import schema as K
    from omni_prod.site_content.agents import _stated_colours
    route = forced_route(prompt, year)
    from omni_prod.site_content import facts as Fx
    sheet = Fx.fact_sheet(prompt)
    offered, _ = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)
    payload = AD.build_payload(route, sheet, offered, locked=_stated_colours(route), script=route.script)
    from omni_prod.model_gateway import ANTHROPIC_JSON_ONLY_RULE
    return len((AD.SYSTEM + ANTHROPIC_JSON_ONLY_RULE).encode('utf-8')) + len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))


# ---- one label ---------------------------------------------------------------------------------------------------
def run_label(prompt: str, year: str, pinned: dict[str, Pin], contestant_endpoint: str, plans: list[RolePlan],
              ledger: Ledger) -> tuple[str, list[dict], dict]:
    """(the page's HTML, every call's record, the crew's evidence) for one contestant."""
    from types import SimpleNamespace
    from omni_prod.site_content import agents as A
    from omni_prod.site_content.art_director import ArtDirector
    from omni_prod.site_content.page_developer import PageDeveloper
    from omni_prod.site_content.render import PAGE
    by_role = {p.role: p for p in plans}
    director_gw = PinnedGateway(pinned[contestant_endpoint], role='art_director', ledger=ledger, plan=by_role['art_director'])
    copy_gw = PinnedGateway(pinned[FIXED_MODEL], role='copywriter', ledger=ledger, plan=by_role['copywriter'])
    dev_gw = PinnedGateway(pinned[FIXED_MODEL], role='developer', ledger=ledger, plan=by_role['developer'])
    core = SimpleNamespace(site_route=forced_route(prompt, year), site_report={}, site_feedback=[], site_sheet=None,
                           site_legal_written={}, site_rendered=None, site_brief=None, design_contract=None)
    generator = A.ContentSiteGenerator(core, A.ContentAgent(copy_gw), A.ContentRepairAgent(copy_gw),
                                       art_director=ArtDirector(director_gw), developer=PageDeveloper(dev_gw), reviewer=None)
    core.generator = generator
    records = lambda: director_gw.records + copy_gw.records + dev_gw.records  # noqa: E731
    try:
        files = {p.path: p.content for p in generator.generate(None)}
    except Exception as exc:
        exc.records = records()          # the calls made are sealed also when the label fails
        exc.evidence = core.site_report
        raise
    if PAGE not in files:
        raise HarnessError('NO_PAGE', f'the crew wrote no {PAGE}')
    return files[PAGE], records(), core.site_report


def screenshot(html_path: pathlib.Path, out_dir: pathlib.Path, label: str) -> list[pathlib.Path]:
    """Full-page PNGs at each VIEWPORTS size, headless chromium (the pre-installed Playwright; nothing is installed)."""
    from playwright.sync_api import sync_playwright
    shots = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for name, width, height in VIEWPORTS:
                page = browser.new_page(viewport={'width': width, 'height': height})
                page.goto(html_path.resolve().as_uri(), wait_until='load', timeout=60_000)
                target = out_dir / f'{label}-{name}-{width}.png'
                page.screenshot(path=str(target), full_page=True)
                page.close()
                shots.append(target)
        finally:
            browser.close()
    return shots


# ---- the run -----------------------------------------------------------------------------------------------------
def plan_lines(plans: dict[str, list[RolePlan]], cap: Decimal) -> list[str]:
    lines = []
    for who, ps in plans.items():
        for p in ps:
            lines.append(f'plan {who} {p.role} model={p.model} max_calls={p.max_calls} max_tokens={p.max_tokens} '
                         f'max_input_bytes={p.input_bytes} worst_case={usd(p.worst_usd())} (estimate: list price x caps)')
        lines.append(f'plan {who} total worst_case={usd(sum((p.worst_usd() for p in ps), Decimal("0")))}')
    lines.append(f'plan run total worst_case={usd(worst_case(plans))} cap={usd(cap)}')
    return lines


def main(argv=None, env=None, out=print) -> int:
    env = os.environ if env is None else env
    stray = sorted(k for k in env if k.upper().startswith('BLIND_DESIGN_TEST_'))
    if stray:                                   # the cap has no setting: an unknown one is an error, never ignored
        out(f'::error title={TITLE}::UNKNOWN_SETTING: {", ".join(stray)}; the cap is a constant of this file; nothing is called')
        return 1
    parser = argparse.ArgumentParser(prog=TITLE)
    parser.add_argument('--mode', required=True, choices=MODES)
    parser.add_argument('--out', default='blind-design-test-out')
    args = parser.parse_args(argv)
    say = lambda text: out(scrub(text, env))  # noqa: E731
    prompt = load_prompt()
    year = str(datetime.date.today().year)
    pinned = pins(env)
    plans = role_plans(pinned)
    say(f'brief {FIXTURE.name} sha256={hashlib.sha256(prompt.encode("utf-8")).hexdigest()}')
    say(f'production route for this brief: {production_route_reason(prompt)}; this test FORCES the library route, '
        'renders no picture, and pins every model (no router)')
    size = director_payload_bytes(prompt, year)
    say(f'art director first request: {size} bytes (bound {INPUT_BYTES["art_director"]})')
    if size > INPUT_BYTES['art_director']:
        say(f'::error title={TITLE}::ROLE_BOUND_EXCEEDED: the art director\'s first request is above its bound')
        return 1
    for line in plan_lines(plans, TOTAL_CAP_USD):
        say(line)
    total = worst_case(plans)
    say(f'the cap is on ACTUAL spend: every call is refused when spent + its own worst case would pass {usd(TOTAL_CAP_USD)}; '
        f'the run total above is information, not a spend')
    if args.mode == 'dry-run':
        say(f'::notice title={TITLE}::dry run: no call made, $0 spent; worst case {usd(total)} (estimate), cap on actual spend '
            f'{usd(TOTAL_CAP_USD)}')
        return 0
    missing = sorted(n for n, p in pinned.items() if p.endpoint is None)
    if missing:
        say(f'::error title={TITLE}::NO_KEY: no key for {len(missing)} endpoint(s); nothing is called')
        return 1
    return run(prompt, year, pinned, plans, pathlib.Path(args.out), env, say)


def run(prompt, year, pinned, plans, out_dir: pathlib.Path, env, say) -> int:
    public, sealed = out_dir / 'public', out_dir / 'sealed'
    public.mkdir(parents=True, exist_ok=True)
    sealed.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(sealed / 'run.log', encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(name)s %(levelname)s %(message)s'))
    handler.addFilter(_ScrubFilter(env))
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    for h in saved[0]:
        root.removeHandler(h)                   # nothing the pipeline logs reaches stdout (a model name would unblind)
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        return _run_labels(prompt, year, pinned, plans, public, sealed, env, say)
    finally:
        root.removeHandler(handler)
        handler.close()
        for h in saved[0]:
            root.addHandler(h)
        root.setLevel(saved[1])


class _ScrubFilter(logging.Filter):
    def __init__(self, env):
        super().__init__()
        self.env = env

    def filter(self, record):
        record.msg, record.args = scrub(record.getMessage(), self.env), ()
        return True


def _sealed_json(value, env):
    return json.loads(scrub(json.dumps(value, ensure_ascii=False, default=str), env))


def _run_labels(prompt, year, pinned, plans, public: pathlib.Path, sealed: pathlib.Path, env, say) -> int:
    mapping, sealed_bytes, digest = blind()
    (sealed / 'mapping.json').write_bytes(sealed_bytes)
    (public / 'commitment.txt').write_text(f'sha256 {digest}  sealed/mapping.json\n', encoding='utf-8')
    say(f'::notice title={TITLE}::sealed mapping sha256 {digest}')
    try:
        ledger = Ledger(TOTAL_CAP_USD, path=sealed / 'spend-ledger.json')
    except HarnessError as exc:
        say(f'::error title={TITLE}::{exc.name}: {exc.detail}')
        return 1
    if ledger.spent or ledger.recovered:
        say(f'::notice title={TITLE}::spend read from the ledger: {usd(ledger.spent)} of {usd(TOTAL_CAP_USD)} '
            f'(of it never settled, counted at its worst case: {usd(ledger.recovered)})')
    statuses, sealed_records = {}, {}
    stopped = None
    for label in LABELS:
        who, endpoint = mapping[label]['contestant'], mapping[label]['endpoint']
        try:
            html, records, evidence = run_label(prompt, year, pinned, endpoint, plans[who], ledger)
            if ledger.stopped:                  # a stop the crew absorbed (its own handler) still stops the run
                raise CapExceeded('a call was refused at the cap during this label', ledger.spent, ledger.cap)
            site = public / label
            site.mkdir(exist_ok=True)
            page = site / 'index.html'
            page.write_text(html, encoding='utf-8')
            shots = screenshot(page, public, label)
        except Exception as exc:
            name = exc.name if isinstance(exc, HarnessError) else type(exc).__name__
            statuses[label] = ('INVALID' if isinstance(exc, PinnedModelSubstituted)
                               else 'STOPPED' if isinstance(exc, CapExceeded) else 'FAILED')
            sealed_records[label] = {'status': statuses[label], 'error': scrub(f'{name}: {exc}', env)[:2000],
                                     'calls': _sealed_json(getattr(exc, 'records', []), env),
                                     'evidence': _sealed_json(getattr(exc, 'evidence', {}), env)}
            say(f'::error title={TITLE}::label {label} {statuses[label]}: {name}')
            if isinstance(exc, CapExceeded):
                stopped = {k: v for k, v in (ledger.stopped or {'error': 'CAP_EXCEEDED', 'spent_usd': str(ledger.spent),
                                                                'limit_usd': str(ledger.cap)}).items()
                           if k != 'call_worst_usd'}      # a per-call price would name the contestant's model
                break                           # the cap is the run's: no further label may start
            continue
        statuses[label] = 'OK'
        sealed_records[label] = {'status': 'OK', 'calls': _sealed_json(records, env),
                                 'cost_usd': str(sum((Decimal(r['cost_usd']) for r in records), Decimal('0'))),
                                 'evidence': _sealed_json(evidence, env)}
        say(f'::notice title={TITLE}::label {label} OK: {", ".join(s.name for s in shots)}')
    for label in LABELS:
        statuses.setdefault(label, 'NOT_RUN')
    (sealed / 'records.json').write_text(scrub(json.dumps(sealed_records, ensure_ascii=False, indent=1, default=str), env),
                                         encoding='utf-8')
    (public / 'summary.json').write_text(json.dumps({'labels': statuses, 'total_cost_usd': str(ledger.spent),
                                                     'cap_usd': str(TOTAL_CAP_USD), 'run_status': 'STOPPED' if stopped else 'COMPLETE',
                                                     'stopped': stopped, 'commitment_sha256': digest},
                                                    indent=1), encoding='utf-8')
    if stopped:
        say(f'::error title={TITLE}::STOPPED at the cap: spent {usd(ledger.spent)} of {usd(TOTAL_CAP_USD)}; '
            f'no further call was sent')
    say(f'::notice title={TITLE}::total cost {usd(ledger.spent)} of the cap {usd(TOTAL_CAP_USD)}')
    return 0 if all(statuses[label] == 'OK' for label in LABELS) else 1

if __name__ == '__main__':
    sys.exit(main())
