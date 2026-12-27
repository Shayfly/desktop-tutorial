from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass, asdict
from pathlib import Path
import functools
import hashlib
import importlib
import json
import os
import time
from typing import Callable

@dataclass(frozen=True)
class BenchmarkCase:
    id: str
    category: str
    prompt: str
    difficulty: str='standard'

_DOMAINS = {
    'web': 'responsive public website with CMS, forms, SEO, analytics and accessibility',
    'saas': 'multi-tenant SaaS with organizations, RBAC, audit history, billing boundaries and exports',
    'crm': 'CRM with contacts, companies, pipeline, tasks, notes, permissions and reporting',
    'marketplace': 'two-sided marketplace with listings, search, bookings/orders, reviews, payouts ledger and disputes',
    'commerce': 'ecommerce system with catalog, inventory, cart, checkout adapter, orders, refunds and admin',
    'booking': 'booking platform with resource calendars, availability, cancellation rules, reminders and admin',
    'realtime': 'realtime collaboration product with presence, event streams, reconnect logic and moderation',
    'mobile': 'mobile-first product with offline-safe state, camera/file flows, notifications design and sync conflicts',
    'analytics': 'analytics application with ingestion API, dashboards, cohorts, funnels, scheduled exports and retention',
    'operations': 'operations system with work orders, owners, SLAs, status history, attachments and dashboards',
    'finance': 'finance workflow with invoices, ledger entries, reconciliation, aging, exports and audit controls',
    'education': 'learning platform with courses, lessons, progress, quizzes, roles and teacher analytics',
    'creator': 'creator platform with memberships, gated content, moderation, notifications and subscription boundaries',
    'ai': 'AI application with retrieval/tool interfaces, citations, model routing, quotas and evaluation hooks',
    'automation': 'workflow automation system with triggers, actions, retries, idempotency, secrets and run history',
    'developer': 'developer platform with projects, environments, API keys, logs, webhooks, quotas and team roles',
    'support': 'customer support desk with inbox, assignment, SLAs, macros, knowledge base and analytics',
    'logistics': 'logistics platform with dispatch, drivers, routes, status events, proof of delivery and operations map',
    'game2d': '2D game project with player loop, menus, save state, controller input, audio hooks and testable game rules',
    'game3d': '3D game prototype with player controller, camera, physics, progression, menus, audio hooks and performance budget',
}
_VARIANTS = (
    ('01','standard','Make it production-structured, responsive and accessible.'),
    ('02','standard','Add multilingual English/Hebrew support with RTL and locale-safe formatting.'),
    ('03','advanced','Add organization/team permissions, audit history and immutable versioning.'),
    ('04','advanced','Add resilient background jobs, retries, idempotency and failure recovery.'),
    ('05','advanced','Add realtime updates, optimistic UI and reconnection behavior where appropriate.'),
    ('06','advanced','Add integrations through secret references only; never hard-code credentials.'),
    ('07','hard','Add load-aware architecture, caching, rate limits, observability and SLO instrumentation.'),
    ('08','hard','Add security threat controls, abuse prevention, least privilege and hostile-input tests.'),
    ('09','hard','Add mobile-friendly UX, offline/degraded-state behavior and export/import paths.'),
    ('10','hard','Add CI, deployment manifest, rollback plan, acceptance tests and cost-conscious architecture.'),
)

CASES = tuple(
    BenchmarkCase(f'{category}-{suffix}', category, f'Build a {description}. {extra}', difficulty)
    for category, description in _DOMAINS.items()
    for suffix, difficulty, extra in _VARIANTS
)

@dataclass
class BenchmarkResult:
    case_id: str
    category: str
    status: str
    repair_rounds: int
    duration_ms: int
    file_count: int
    error: str = ''
    difficulty: str = 'standard'

class BenchmarkRunner:
    def __init__(self, engine_factory: Callable[[], object]):
        self.engine_factory = engine_factory

    def run(self, cases: tuple[BenchmarkCase, ...] = CASES) -> list[BenchmarkResult]:
        out=[]
        for case in cases:
            started=time.monotonic()
            try:
                result=self.engine_factory().build(case.prompt)
                out.append(BenchmarkResult(case.id,case.category,result.status,result.repair_rounds,
                    int((time.monotonic()-started)*1000),len(result.repository),'',case.difficulty))
            except Exception as exc:
                out.append(BenchmarkResult(case.id,case.category,'error',0,
                    int((time.monotonic()-started)*1000),0,str(exc)[:500],case.difficulty))
        return out

    @staticmethod
    def summarize(results: list[BenchmarkResult]) -> dict:
        total=len(results)
        ready=sum(1 for r in results if r.status=='ready')
        durations=sorted(r.duration_ms for r in results)
        p95=durations[min(len(durations)-1,int((len(durations)-1)*.95))] if durations else 0
        by_category={}
        for r in results:
            d=by_category.setdefault(r.category,{'total':0,'ready':0})
            d['total']+=1; d['ready']+= int(r.status=='ready')
        return {'cases':total,'ready':ready,'success_rate':round(ready/total,4) if total else 0,
                'p95_duration_ms':p95,'by_category':by_category}

    @staticmethod
    def write(path: str | Path, results: list[BenchmarkResult]) -> None:
        payload={'schema':2,**BenchmarkRunner.summarize(results),'results':[asdict(r) for r in results]}
        Path(path).write_text(json.dumps(payload, indent=2), encoding='utf-8')


# ---- the brief pack: planning check (wave 1, track E17, 2026-12-24) ---------------------------------------------------
# CASES above are 200 generated one-line prompts with no expectation of their own. The pack in benchmarks/ is the
# opposite: a customer's whole brief, with what the platform must understand and plan from it. This is the free layer:
# no build, no model, no payment. Its result is a PLANNING CHECK and never says that a build of the brief succeeded.
# It measures. Nothing in the product or in CI may stop on its score without the owner's decision (benchmarks/README.md).
PLANNING_LABEL = 'planning check'
PACK = Path(__file__).resolve().parents[1] / 'benchmarks'
# The rollout of games is a deployment flag. The pack is planned as the owner's account sees it, and the result says so.
PLANNING_FLAGS = {'OMNI_OUTPUT_GAME': 'owner'}
OPS = ('equals', 'includes', 'excludes')
FACTS = ('family', 'status', 'capabilities', 'infrastructure', 'roles', 'data', 'integrations', 'persistence', 'login',
         'screens', 'fighting_game', 'fighters')
# The same brief pasted straight into a build, without discovery's decisions: `raw.<fact>` of the contract alone.
CONTRACT_FACTS = ('status', 'capabilities', 'infrastructure', 'roles', 'data', 'integrations', 'persistence')
FACTS += tuple(f'raw.{f}' for f in CONTRACT_FACTS)


class PackError(ValueError):
    """A case file that cannot be trusted: refused whole, never read in part."""


def load_case(path: str | Path) -> dict:
    """One case with its brief's text. Every rule of the format is checked here (benchmarks/README.md)."""
    path = Path(path)
    case = json.loads(path.read_text(encoding='utf-8'))

    def need(ok, why):
        if not ok:
            raise PackError(f'{path.name}: {why}')

    for key in ('id', 'title', 'brief', 'brief_sha256', 'mandatory', 'expected_outcome', 'planning', 'build'):
        need(case.get(key), f'{key} is missing or empty')
    need(case['id'] == path.stem, 'id is not the file name')
    raw = (path.parents[1] / 'briefs' / case['brief']).read_bytes()
    need(hashlib.sha256(raw).hexdigest() == case['brief_sha256'], 'the brief is not the text this case was written for')
    case['text'] = raw.decode('utf-8')
    plan = case['planning']
    ids = [c['id'] for c in plan['checks']]
    need(ids and len(set(ids)) == len(ids), 'planning checks are missing or repeat an id')
    need(0 < plan['pass_score'] <= 1, 'pass_score must be above 0 and at most 1')
    for c in plan['checks']:
        need(c.get('what') and c.get('fact') in FACTS and c.get('op') in OPS and 'value' in c, f'check {c["id"]} is not complete')
        need(c['op'] == 'equals' or (isinstance(c['value'], list) and c['value']), f'check {c["id"]} needs a list of values')
        need(type(c.get('must', True)) is bool, f'check {c["id"]}: must is true or false')
        known = c.get('known_failure')
        need(known is None or all(k in known for k in ('observed', 'recorded_on', 'cause')), f'check {c["id"]}: the known failure is not complete')
        until = (known or {}).get('until')
        need(until is None or set(until) == {'call', 'args', 'returns'}, f'check {c["id"]}: until is a call, its args and what it returns')
    flipped, passed = set(), set()
    for counter in plan['counter_briefs']:
        need(set(counter['flips']) <= set(ids), f'counter-brief {counter["id"]} flips an unknown check')
        need(counter_text(case, counter) != case['text'], f'counter-brief {counter["id"]} changes nothing')
        flipped |= set(counter['flips'])
    need(flipped == set(ids), f'no counter-brief proves that these can fail: {sorted(set(ids) - flipped)}')
    for pro in plan.get('pro_briefs', ()):
        need(set(pro['passes']) <= set(ids), f'pro-brief {pro["id"]} passes an unknown check')
        passed |= set(pro['passes'])
    unproved = {c['id'] for c in plan['checks'] if c.get('known_failure')} - passed
    need(not unproved, f'no pro-brief proves that these known failures can pass: {sorted(unproved)}')
    covered = {i for m in case['mandatory'] for i in m['planning']}
    need(covered == set(ids), f'mandatory requirements and planning checks do not match: {sorted(covered ^ set(ids))}')
    need(case['build'].get('status') == 'designed, never run', 'the paid layer is only designed: only the owner runs it')
    need(case['build'].get('checks') and all(b.get('what') and b.get('evidence') for b in case['build']['checks']),
         'every build check names its evidence')
    return case


def load_pack(folder: str | Path = PACK) -> list[dict]:
    paths = sorted((Path(folder) / 'cases').glob('*.json'))
    if not paths:
        raise PackError(f'no case in {folder}')
    return [load_case(p) for p in paths]


def counter_text(case: dict, counter: dict) -> str:
    """The text of a counter-brief or a pro-brief: the brief with words replaced or appended, or another short request
    (`text`)."""
    if 'text' in counter:
        return counter['text']
    text = case['text']
    for old, new in counter.get('replace', ()):
        if old not in text:
            raise PackError(f'{case["id"]}: brief {counter["id"]} replaces words the brief does not have: {old}')
        text = text.replace(old, new)
    return text + counter.get('append', '')


@contextmanager
def _planning_flags():
    before = {k: os.environ.get(k) for k in PLANNING_FLAGS}
    os.environ.update(PLANNING_FLAGS)
    try:
        yield
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _contract_facts(contract) -> dict:
    return dict(zip(CONTRACT_FACTS, (
        contract.status.value, [r.key for r in contract.capability_plan.requirements], [r.kind for r in contract.infrastructure],
        list(contract.user_roles), list(contract.data_requirements), list(contract.required_integrations), contract.persistence)))


def _completed(brief, answers: dict):
    """The brief completed as the product requires before it plans a paid build (409 brief_incomplete otherwise): a question
    that may never be defaulted takes the case's recorded answer, every other one is delegated. Nothing is guessed: a missing
    answer, or a brief that stays incomplete, raises."""
    from . import discovery
    for _ in range(len(discovery.QUESTIONS)):                      # bounded: the catalogue is finite
        still_open = discovery.pending(brief)
        if not still_open:
            break
        asked = discovery.must_ask(brief)
        if asked:
            q = asked[0]
            if q.id not in answers:
                raise PackError(f'no recorded answer to {q.id!r}, a question the customer must answer')
            brief = discovery.answer(brief, {q.id: answers[q.id]})
        else:
            brief = discovery.answer(brief, {q.id: discovery.DELEGATE for q in still_open})
    if not discovery.complete(brief):
        raise PackError(f'the brief stays incomplete: {discovery.missing(brief)}')
    return brief


def _compiled(prompt: str) -> dict:
    from .product_architect import ProductArchitect
    return _contract_facts(ProductArchitect().compile(prompt, project_id='benchmark-planning', contract_version=1))


def compiles_to(fact: str, value: str, text: str) -> bool:
    """For `until`: does the compiler alone still plan `value` under `fact` for this small text? It asks the whole compile, so
    a symptom with several causes ends only when all of them are fixed."""
    from .product_architect import ProductArchitect
    with _planning_flags():
        contract = ProductArchitect().compile(text, project_id='benchmark-probe', contract_version=1)
    return value in _contract_facts(contract)[fact]


def planning_facts(text: str, answers: dict | None = None) -> dict:
    """What the platform understands and plans from a brief, without a model: discovery in "you decide" mode, completed with
    the recorded `answers`, then the prompt a build starts from. `raw.*` is the compiler alone on the text without the
    approved decisions. No paid build takes that path (a paid build requires an approval); it shows what the compiler
    reads in the customer's words."""
    from . import discovery, game_roster
    from .intake.families import brief_family
    with _planning_flags():
        brief = _completed(discovery.start(text, discovery.RECOMMEND), answers or {})
        planned, raw = (_compiled(p) for p in (discovery.build_prompt(brief)[0], text))
        fight = game_roster.is_fight(text)
        values = brief.values()
        return {
            'family': brief_family(brief),
            **planned,
            **{f'raw.{k}': v for k, v in raw.items()},
            'login': values.get('login', ''),
            'screens': values.get('screens', ''),
            'fighting_game': fight,
            'fighters': game_roster.fighters_asked(text) if fight else None,
        }


def wrong(check: dict, facts: dict):
    """What is wrong with the fact by this check, or None: the actual value, the values missing, or the values that must not be there."""
    actual, value = facts[check['fact']], check['value']
    if check['op'] == 'equals':
        return None if actual == value else {'is': actual}
    if check['op'] == 'includes':
        out = [v for v in value if v not in actual]
        return {'missing': out} if out else None
    out = [v for v in value if v in actual]
    return {'unwanted': out} if out else None


def _in_product(until: dict) -> bool:
    """Does the product behave as the fix does: "module:name" called with `args` returns `returns`. A name alone proves nothing,
    and a name that is not there raises: a record that points at nothing must not excuse anything."""
    module, _, name = until['call'].partition(':')
    try:
        call = functools.reduce(getattr, name.split('.'), importlib.import_module(module))
    except (ModuleNotFoundError, AttributeError) as exc:
        raise PackError(f'until names {until["call"]!r}, which is not there: {exc}') from exc
    return json.loads(json.dumps(call(*until['args']))) == until['returns']


def check_row(check: dict, facts: dict) -> dict:
    """pass | fail | known_failure. A known failure is excused only while it is exactly the recorded one, and, when the
    record says how the fixed product behaves (`until`), only until the product behaves so."""
    found, known = wrong(check, facts), check.get('known_failure')
    row = {'id': check['id'], 'what': check['what'], 'must': check.get('must', True), 'status': 'fail' if found else 'pass', 'wrong': found}
    if known and not found:
        row['note'] = 'the recorded failure no longer happens: remove the record'
    elif known and found == known['observed'] and not (known.get('until') and _in_product(known['until'])):
        row.update(status='known_failure', cause=known['cause'])
    return row


def score_case(case: dict, facts: dict) -> dict:
    """A known failure is a failure in the score. Only the outcome tells it apart, so that a new fault is never lost among the old."""
    rows = [check_row(c, facts) for c in case['planning']['checks']]
    score = round(sum(r['status'] == 'pass' for r in rows) / len(rows), 4)
    new = [r for r in rows if r['status'] == 'fail']
    below = score < case['planning']['pass_score']
    if any(r['must'] for r in new) or (new and below):
        outcome = 'fail'
    elif any(r['status'] == 'known_failure' for r in rows):
        outcome = 'known_failure'                                  # never a pass, however high the score
    else:
        outcome = 'pass'
    return {'id': case['id'], 'label': PLANNING_LABEL, 'outcome': outcome, 'score': score,
            'pass_score': case['planning']['pass_score'], 'checks': rows}


def prove_checks(case: dict, facts: dict, facts_of: Callable[[str, dict], dict] = planning_facts) -> list[dict]:
    """Can each expectation fail? Every counter-brief goes through the same path, and each check it names must fail on it.
    `already failing`: it fails on the brief itself too, on this version. A check that passes on its counter-brief is `dead`:
    it measures nothing. And can each known failure pass? On its pro-brief it `can pass`; `cannot pass` means the check or
    its record is wrong (a misspelt value fails for ever and reads as the known fault)."""
    checks, out = {c['id']: c for c in case['planning']['checks']}, []
    answers = case['planning'].get('answers', {})
    for counter in case['planning']['counter_briefs']:
        changed = facts_of(counter_text(case, counter), {**answers, **counter.get('answers', {})})
        for cid in counter['flips']:
            state = 'dead' if not wrong(checks[cid], changed) else ('already failing' if wrong(checks[cid], facts) else 'caught')
            out.append({'check': cid, 'counter_brief': counter['id'], 'state': state})
    for pro in case['planning'].get('pro_briefs', ()):
        other = facts_of(counter_text(case, pro), {**answers, **pro.get('answers', {})})
        out.extend({'check': cid, 'pro_brief': pro['id'], 'state': 'cannot pass' if wrong(checks[cid], other) else 'can pass'}
                   for cid in pro['passes'])
    return out


def run_planning_check(pack: list[dict], *, prove: bool = True) -> dict:
    started, results = time.monotonic(), []
    for case in pack:
        t = time.monotonic()
        try:
            facts = planning_facts(case['text'], case['planning'].get('answers', {}))
            row = {**score_case(case, facts), 'facts': facts, 'proof': prove_checks(case, facts) if prove else []}
        except Exception as exc:  # a brief that cannot be planned is a result of its own, never a missing row
            row = {'id': case['id'], 'label': PLANNING_LABEL, 'outcome': 'error', 'score': 0.0,
                   'pass_score': case['planning']['pass_score'], 'checks': [], 'proof': [], 'error': f'{type(exc).__name__}: {exc}'[:500]}
        results.append({**row, 'duration_ms': int((time.monotonic() - t) * 1000)})
    outcomes = {o: sum(r['outcome'] == o for r in results) for o in ('pass', 'known_failure', 'fail', 'error')}
    return {'schema': 'benchmark-planning/1', 'label': PLANNING_LABEL,
            'note': 'What the platform understands and plans, without a model. No product was built; this is not a build result.',
            'flags': dict(PLANNING_FLAGS), 'cases': len(results), 'outcomes': outcomes,
            'dead_checks': [f'{r["id"]}/{p["check"]}' for r in results for p in r['proof'] if p['state'] == 'dead'],
            'stuck_checks': [f'{r["id"]}/{p["check"]}' for r in results for p in r['proof'] if p['state'] == 'cannot pass'],
            # a record whose failure no longer happens would excuse the next regression to the same value
            'stale_records': [f'{r["id"]}/{c["id"]}' for r in results for c in r['checks'] if 'note' in c],
            'wall_ms': int((time.monotonic() - started) * 1000), 'results': results}
