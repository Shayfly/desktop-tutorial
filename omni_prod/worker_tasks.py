from __future__ import annotations

"""RQ worker entrypoints: M1 durable async builds and M3 real running previews.

Each entrypoint is a thin wrapper that lazily imports `.investor_app` (so this
module stays importable without fastapi) and delegates to a `_run_*` function
whose dependencies are all injected. The `_run_*` functions hold every
decision -- billing, gates, state transitions, cleanup -- and are what
tests/test_m3_preview_logic.py exercises.

M1 history (still true): the worker drives the real AI engine
(`AutonomousProductEngine` via investor_app._live_components()), not
`_v28.engine` (`UnifiedOmniEngine`, the deterministic template engine) --
calling the latter would be the "deterministic template fallback that pretends
an AI build succeeded" the master directive forbids.

M3 Revision 2 / M1 blocker resolution changes, each verified against real code:

* Billing. Failures no longer blindly `release()`. The directive refers to a
  `budget.provider_cost_usd`; no such object exists anywhere in this codebase
  (`AutonomousResult` carries no cost, and `OpenAICompatibleGateway` discards
  the provider's `usage` block). The only real spend signal is
  `RoutedModelGateway.state` -- `external_spend_usd` / `external_calls`,
  incremented by `model_policy.authorize_model_call()` for every external
  model call the platform authorized and dispatched. That is what is used,
  and it is labelled in the build evidence as an authorized-estimate ledger,
  not provider-measured usage. Rule: READY -> settle(actual=spent);
  FAILED with spent > 0 or any external call -> settle(actual=spent);
  FAILED with no external spend -> release().
  `_live_engine()` discarded the gateway, so the worker now uses
  `_live_components()` (engine, gateway) -- the same call the synchronous
  live-build endpoints make.

* Gates. READY previously meant only `result.status == 'ready'` (sandbox
  verification). The canonical synchronous path (`v28_live_build`) computes
  release readiness as verification AND `assess_repository` AND
  `hostile_repository_scan` AND `rights.assess(...).publish_allowed`, and adds
  the creative manifest, rights manifest and plan branding/provenance to the
  committed repository. The async worker now does exactly the same, so it is
  a real replacement for that path rather than a weaker shadow of it.
"""

import dataclasses
import json
import logging
import os
import re
import socket
import time
from decimal import Decimal

from . import media_timing
from .models import BuildStatus
from .build_contract import BuildContract, BuildContractStatus
from .capability_worker import CapabilityStageBlocked
from .image_match import ROLLOUT_NOT_RUN as IMAGE_ROLLOUT_NOT_RUN, enabled_for as image_match_enabled
from .infrastructure_provisioner import InfrastructureStageBlocked
from .build_control import BuildCancelled, BuildControl, ControlledExecutor, install as install_build_control


def set_acceptance_scope(engine, contract: dict | None) -> None:
    """Requirements-aware acceptance: hand the approved contract's scope to the
    in-build behavioural acceptance (no contract -> strict floor)."""
    from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
    target = find_in_chain(getattr(engine, 'executor', None), BehaviorAcceptanceExecutor)
    if target is None or not contract:
        return
    target.scope = {k: contract.get(k) for k in ('infrastructure', 'required_integrations', 'user_roles',
                                                  'defaults_applied', 'prompt')}


APPROVED_PREFIX = 'APPROVED-'


def merge_approved_criteria(spec, criteria: list[dict]):
    """ADWv1 G3: the customer-approved acceptance criteria (intake-requirements/1,
    bound to the build with its plan) become acceptance criteria of the build's
    spec under platform-owned ids (APPROVED-AC1 ...). The behavioural acceptance
    runner already requires a passing HTTP step for every spec acceptance id,
    so each approved criterion must be exercised; the model may enrich the spec
    but cannot drop these. Deterministic, no model call.

    A criterion no HTTP step can prove (contracts.judged_outside_http: the layout, the language) becomes a requirement
    without an acceptance id: the code must meet it, and the release report says what measured it, or that nothing did."""
    from .planning.contracts import judged_outside_http
    from .product_spec import ProductSpec
    d = spec.to_dict()
    req_ids = {r['id'] for r in d['requirements']}
    acc_ids = {a['id'] for a in d['acceptance']}
    for a in criteria or []:
        aid, text = str(a.get('id') or '').strip(), str(a.get('given_when_then') or '').strip()
        if not aid or not text:
            raise ValueError(f'approved acceptance criterion without id/text: {a!r}')
        rid = APPROVED_PREFIX + (str(a.get('covers') or '').strip() or aid)
        if judged_outside_http(a)[0]:
            if rid not in req_ids:
                d['requirements'].append({'id': rid, 'kind': 'quality', 'mandatory': False, 'text': (
                    f'Customer-approved requirement, the product must meet it: {text}'[:1900] +
                    ' (No HTTP step can prove it: add none for it.)')})
                req_ids.add(rid)
            continue
        if rid not in req_ids:
            d['requirements'].append({'id': rid, 'text': f'Customer-approved requirement: {text}'[:2000],
                                      'kind': 'functional', 'mandatory': True})
            req_ids.add(rid)
        if APPROVED_PREFIX + aid not in acc_ids:
            d['acceptance'].append({'id': APPROVED_PREFIX + aid, 'requirement_id': rid, 'text': text[:2000]})
            acc_ids.add(APPROVED_PREFIX + aid)
    return ProductSpec.from_dict(d)


class ApprovedCriteriaArchitect:
    """Wraps the engine's architect: every spec it returns carries the approved criteria."""

    def __init__(self, inner, criteria: list[dict]):
        self._inner = inner
        self.criteria = list(criteria)
        self.approved_ids = [APPROVED_PREFIX + str(a.get('id')) for a in self.criteria]

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        return merge_approved_criteria(self._inner.create_spec(prompt, *args, **kwargs), self.criteria)


def install_approved_criteria(engine, plan_binding: dict | None) -> bool:
    """Plan-governed builds (OMNI_PLAN_DRIVEN=owner) only: bind the approved criteria
    of the build's plan to its spec. Returns whether they were installed."""
    criteria = (plan_binding or {}).get('acceptance_criteria')
    if not criteria or getattr(engine, 'architect', None) is None:
        return False
    if not isinstance(engine.architect, ApprovedCriteriaArchitect):
        # kept on the engine too: later stages wrap the architect again, and the release report must still find what was bound
        engine.approved_criteria = engine.architect = ApprovedCriteriaArchitect(engine.architect, criteria)
    return True


def approved_criteria_evidence(engine) -> dict | None:
    arch = getattr(engine, 'approved_criteria', None)
    if not isinstance(arch, ApprovedCriteriaArchitect):
        return None
    return {'ids': list(arch.approved_ids), 'criteria': list(arch.criteria)}


def game_behavior(chain) -> dict | None:
    """A game's behavioural verdict: the last play of its game_probe stage (game_kit.builder), or None when there is no such stage."""
    from .behavior_acceptance import find_in_chain
    from .game_kit.builder import GameProbeExecutor
    stage = find_in_chain(chain, GameProbeExecutor)
    return None if stage is None else stage.last_behavior


def behavior_evidence(engine) -> dict | None:
    from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
    target = find_in_chain(getattr(engine, 'executor', None), BehaviorAcceptanceExecutor)
    if target is None:
        played = game_behavior(getattr(engine, 'executor', None))      # a game has no HTTP plan: game_probe is its behaviour
        return {'last': played, 'rounds': []} if played is not None else None
    return {'last': target.last_report, 'rounds': list(target.history)}


class RoundEvidence:
    """The stage evidence each verified round produced, paired with that round's snapshot sha256 (round_snapshots).

    bld_cb2d1b90a90f430c98603d14f8afa1a8: the stored version was round 0, but every stage row was built from the
    executors' LAST state -- round 6, a discarded candidate: the review row read PASS (round 6 had no blocking
    finding) for a version that still had four. A stage that did not run in a round (the threshold failed before it)
    has None for that round, never the evidence of an earlier one: a new object (or a new review entry) is this
    round's, the same object as at the previous capture is not."""

    SOURCES = ('consistency_gate', 'preview_smoke', 'behavior_acceptance', 'browser_check', 'visual_qa')

    def __init__(self, engine):
        self._engine = engine
        self._seen: dict = {}
        self._reviews_seen = 0
        self.rounds: dict[str, dict] = {}        # sha256 -> {'round', 'evidence'}; a later round with the same sha wins

    def _current(self) -> dict:
        from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
        from .consistency_gate import ConsistencyGateExecutor
        from .preview_smoke import PreviewReadyExecutor
        from .visual_qa import VisualQAExecutor
        chain = getattr(self._engine, 'executor', None)
        find = lambda cls: find_in_chain(chain, cls)
        return {'consistency_gate': getattr(find(ConsistencyGateExecutor), 'last_consistency', None),
                'preview_smoke': getattr(find(PreviewReadyExecutor), 'last_smoke', None),
                'behavior_acceptance': (getattr(find(BehaviorAcceptanceExecutor), 'last_report', None)
                                        or game_behavior(chain)),
                'browser_check': getattr(chain, 'last_probe', None),
                'visual_qa': getattr(find(VisualQAExecutor), 'last_visual', None)}

    def capture(self, index: int, sha256: str) -> None:
        ev = {}
        for name, obj in self._current().items():
            ev[name] = obj if obj is not None and obj is not self._seen.get(name) else None
            self._seen[name] = obj
        reviews = list(getattr(getattr(self._engine, 'executor', None), 'reviews', None) or [])
        ev['product_review'] = reviews if len(reviews) > self._reviews_seen else []   # this round's review is the last
        self._reviews_seen = len(reviews)
        self.rounds[sha256] = {'round': index, 'evidence': ev}

    def for_version(self, sha256: str) -> dict | None:
        return self.rounds.get(sha256)


def kept_round(engine, result) -> dict | None:
    """{'round', 'sha256'} of the round whose version the build kept (the one its stage rows judge), or None."""
    tracker = getattr(engine, 'round_evidence', None)
    if not isinstance(tracker, RoundEvidence) or result is None:
        return None
    from .workspace import _checksum
    sha = _checksum(result.repository)
    kept = tracker.for_version(sha)
    return {'round': kept['round'], 'sha256': sha} if kept is not None else {'round': None, 'sha256': sha}


def install_round_snapshots(engine, workspace, build_id: str, sink: list, control=None) -> None:
    """Directive 2026-10-10 P0.3: store every verified candidate durably
    (object storage, checksum-verified on read) before the next repair, with
    its verification progress and what the loop decided. The loop rolls back
    to the best one; these keys make each round inspectable and restorable."""
    store = getattr(workspace, 'storage', None)
    zip_repo = getattr(workspace, '_zip_repo', None)
    if not hasattr(engine, 'round_hook'):
        return
    tracker = RoundEvidence(engine)
    engine.round_evidence = tracker              # release_quality_report: the stage rows judge the KEPT round

    def hook(index, repo, report, decision, progress):
        from .workspace import _checksum
        entry = {'round': index, 'decision': decision, 'progress': list(progress), 'sha256': _checksum(repo),
                 'failing': sorted({getattr(f, 'acceptance_id', '?') for f in getattr(report, 'failures', ()) or ()})}
        full = (getattr(engine, 'round_failures', None) or {}).get(index)
        if full is not None:                     # every failing check of the round, the summary line expanded
            entry['failing_all'] = sorted({getattr(f, 'acceptance_id', '?') for f in full})
        tracker.capture(index, entry['sha256'])  # before any storage write: a failed upload never loses the pairing
        if store is not None and zip_repo is not None:
            key = f'build-rounds/{build_id}/{index:02d}-{entry["sha256"][:12]}.zip'
            store.put_bytes(key, zip_repo(repo))
            entry['key'] = key
        sink.append(entry)
        if control is not None and decision == 'discarded':
            control.log('info', f'סבב תיקון {index} החמיר את המוצר ונזרק; ממשיכים מהגרסה הטובה ביותר.')
    engine.round_hook = hook


def install_rejected_json_sink(gateway, workspace, build_id: str) -> None:
    """T3 / Matt on #105: every model answer rejected as JSON is written to object storage at the moment it is
    rejected (the FULL raw text and its diagnosis), under build-model-json/<build>/; the build evidence carries the
    manifest (rejected_json_evidence). Without storage nothing is installed and the manifest says so."""
    store = getattr(workspace, 'storage', None)
    if gateway is None or store is None or not callable(getattr(store, 'put_bytes', None)):
        return
    import hashlib
    counter = {'n': 0}

    from .evidence_export import redact as export_redact      # covers Google keys (AIza...) on this base
    from .secret_redaction import redact as layer_redact

    def redact(text: str) -> str:
        return export_redact(layer_redact(text))

    def sink(entry: dict, raw: str) -> str:
        # Private build store (same access and retention as the round snapshots). The text is stored WHOLE (never
        # truncated), through the redaction layer: raw_sha256 is the digest of the original answer, and
        # stored_redacted says whether anything key-shaped was replaced.
        # Matt HOLD on #105 (T3_DIAGNOSTIC_REDACTION_BYPASS): EVERY text-bearing field of the stored object goes
        # through the same layer, not only the raw answer -- diagnostic.starts / trailing_starts are excerpts of it.
        text = redact(raw)
        plain = {k: v for k, v in entry.items() if k not in ('raw', 'raw_truncated')}
        meta = {**plain, **{k: redact_fields(plain[k]) for k in _REJECTED_TEXT_FIELDS if k in plain}}
        body = json.dumps({**meta, 'build_id': build_id,
                           'stored_text': text, 'stored_redacted': text != raw or meta != plain,
                           'stored_truncated': False},
                          ensure_ascii=False).encode()
        key = (f"build-model-json/{build_id}/{counter['n']:02d}-{entry['task']}-"
               f"{hashlib.sha256(body).hexdigest()[:12]}.json")
        counter['n'] += 1
        store.put_bytes(key, body)
        return key
    gateway.rejected_json_sink = sink


# Text-bearing fields of a rejection entry: excerpts of the model's answer (diagnostic.starts / trailing_starts /
# reason) and exception text (store_error). Identifiers (key, raw_sha256, model ids) are not text and are kept exact.
_REJECTED_TEXT_FIELDS = ('diagnostic', 'store_error')


def redact_fields(value):
    """The rejected-JSON redaction layer applied to every string inside a JSON-shaped value (keys kept)."""
    from .evidence_export import redact as export_redact
    from .secret_redaction import redact as layer_redact
    if isinstance(value, str):
        return export_redact(layer_redact(value))
    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            if k == 'tail_raw_utf8_b64' and isinstance(v, str):
                # Redact the decoded text, then re-encode. Applying the generic
                # long-token filter to Base64 destroys the retained evidence.
                import base64
                decoded = base64.b64decode(v, validate=True).decode('utf-8')
                cleaned[k] = base64.b64encode(redact_fields(decoded).encode('utf-8')).decode('ascii')
            else:
                cleaned[k] = redact_fields(v)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [redact_fields(v) for v in value]
    return value


def rejected_json_evidence(gateway) -> dict:
    """Manifest of the rejected JSON answers of THIS build (the raw text lives at each key).

    Matt HOLD on #105 (T3_DURABLE_FLAG_FALSE_SUCCESS): durability is what the writes ACHIEVED, not whether a sink is
    installed. `rejected_model_json_durable` is True only when there were rejections and every one was stored;
    None when nothing was rejected (nothing to make durable -- not a pass); False otherwise. The state names the
    case: NO_REJECTIONS | ALL_STORED | PARTIAL | NONE_STORED | NO_STORE."""
    rows = list(getattr(gateway, 'rejected_json_manifest', None) or [])
    installed = getattr(gateway, 'rejected_json_sink', None) is not None
    stored = sum(1 for r in rows if r.get('key') and not r.get('store_error'))
    if not rows:
        state, durable = 'NO_REJECTIONS', None
    elif not installed:
        state, durable = 'NO_STORE', False
    elif stored == len(rows):
        state, durable = 'ALL_STORED', True
    elif stored == 0:
        state, durable = 'NONE_STORED', False
    else:
        state, durable = 'PARTIAL', False
    return {'rejected_model_json': [{k: r.get(k) for k in ('model', 'provider_model', 'attempt_seq', 'task',
                                                           'raw_sha256', 'raw_chars', 'key')}
                                    | {'store_error': redact_fields(r.get('store_error')),
                                       'reason': redact_fields((r.get('diagnostic') or {}).get('reason'))} for r in rows],
            'rejected_model_json_durable': durable,
            'rejected_model_json_durability': {'state': state, 'rejected': len(rows), 'stored': stored,
                                               'failed': len(rows) - stored}}


def _install_quarantine_history(jobs, build_id: str) -> None:
    """Michael condition 5: the review asks whether an EARLIER build quarantined the same probe (read-only query)."""
    from . import product_review
    pool = getattr(jobs, 'pool', None) or getattr(jobs, '_pool', None)
    if pool is None:
        product_review._QUARANTINE_HISTORY = None
        return

    def lookup(probe: str):
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT id FROM build_jobs WHERE id <> %s AND evidence_json->'gate_waste'->'quarantined_gates' "
                "@> %s::jsonb ORDER BY created_at DESC LIMIT 1",
                (build_id, json.dumps([{'probe': probe}]))).fetchone()
        return row[0] if row else None

    product_review._QUARANTINE_HISTORY = lookup


def _gate_waste(engine, spent, repair_rounds) -> dict:
    from .behavior_acceptance import find_in_chain
    from .product_review import ProductReviewExecutor
    review = find_in_chain(getattr(engine, 'executor', None), ProductReviewExecutor)
    rounds = int(getattr(review, 'gate_waste_rounds', 0) or 0) if review is not None else 0
    quarantined = list(getattr(review, 'quarantined', []) or []) if review is not None else []
    measured = Decimal(str(getattr(review, 'gate_waste_usd', 0) or 0)) if review is not None else Decimal('0')
    calls = int(getattr(review, 'gate_waste_calls', 0) or 0) if review is not None else 0
    critical = [q for q in quarantined if q.get('critical')]
    return {'rounds': rounds, 'measured_usd': str(measured.quantize(Decimal('0.0001'))), 'model_calls': calls,
            'basis': 'gateway spend between the first repeated review and the quarantine (measured, not estimated)',
            'quarantined_gates': quarantined, 'critical_quarantine': bool(critical),
            # Michael condition 1: a critical gate in quarantine never releases silently.
            'banner': ('בדיקה קריטית הושעתה בבנייה הזו (' + ', '.join(q['skill'] for q in critical) +
                       '). התצוגה המקדימה זמינה; פרסום לפרודקשן חסום עד שהבדיקה תתוקן.') if critical else None}


def _design_reviews(engine) -> list:
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    target = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
    critic = getattr(target, 'design_critic', None) if target is not None else None
    return list(getattr(critic, 'reviews', []) or [])[-8:]


def visual_evidence(engine) -> dict | None:
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    target = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
    return None if target is None else target.last_visual


def install_visual_sink(engine, workspace, build_id: str) -> None:
    """Screenshots of each viewport go to object storage (never to a third party)."""
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    target = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
    store = getattr(workspace, 'storage', None)
    if target is None or store is None:
        return
    import hashlib

    def sink(viewport: str, jpeg: bytes) -> str:
        key = f'build-visual/{build_id}/{viewport}-{hashlib.sha256(jpeg).hexdigest()[:12]}.jpg'
        store.put_bytes(key, jpeg)
        return key
    target.screenshot_sink = sink


def preview_smoke_evidence(engine) -> dict | None:
    from .behavior_acceptance import find_in_chain
    from .preview_smoke import PreviewReadyExecutor
    target = find_in_chain(getattr(engine, 'executor', None), PreviewReadyExecutor)
    return None if target is None else target.last_smoke


def author_models(gateway) -> set[str]:
    """Endpoint names and model ids that wrote or repaired code in this build."""
    names = set()
    for task in ('architecture', 'codegen', 'repair', 'modification'):
        names |= set((getattr(gateway, 'models_by_task', None) or {}).get(task, set()))
    for m in getattr(gateway, 'ranked', ()) or ():
        endpoint = getattr(m, 'endpoint', None)
        if endpoint is not None and endpoint.name in names:
            names.add(endpoint.model)
    return names


def persist_quality_report(pool, report, tenant_key) -> None:
    """Durable stage evidence (migration 035); best effort -- the decision is
    already made and also stored in the build's evidence."""
    if pool is None or report is None:
        return
    try:
        from .release_policy import persist
        persist(pool, report, tenant_key=tenant_key)
    except Exception:
        logging.getLogger(__name__).exception('stage evidence write failed for %s', report.build_id)


def release_quality_report(build_id, engine, gateway, result, quality, security, rights):
    """QualityReport of this build (None if it cannot be built: the policy then
    cannot have been evaluated and the build is not READY by policy)."""
    from .release_policy import build_report
    from .workspace import _checksum
    try:
        executor = getattr(engine, 'executor', None)
        evidence = {
            'consistency_gate': consistency_evidence(engine),
            'preview_smoke': preview_smoke_evidence(engine),
            'behavior_acceptance': behavior_evidence(engine),
            'browser_check': getattr(executor, 'last_probe', None),
            'product_review': list(getattr(executor, 'reviews', None) or []),
            'visual_qa': visual_evidence(engine),
            'approved_acceptance': approved_criteria_evidence(engine),
        }
        tracker = getattr(engine, 'round_evidence', None)
        if isinstance(tracker, RoundEvidence) and not tracker.rounds:
            # an engine that never reported a round (no round hook call): its executors' state is the only evidence
            logging.getLogger(__name__).warning('ROUND_EVIDENCE_NOT_RECORDED build=%s: the stage rows read the '
                                                'executors\' last state', build_id)
        elif isinstance(tracker, RoundEvidence):
            # The rows are bound to this repository's digest, so they read THIS version's round only. A version no
            # round recorded is said as not run -- never filled in from the last candidate.
            kept = tracker.for_version(_checksum(result.repository))
            if kept is None:
                logging.getLogger(__name__).error('KEPT_ROUND_UNKNOWN build=%s: no round recorded this version; its '
                                                  'stage rows say NOT_RUN', build_id)
            ev = kept['evidence'] if kept is not None else {}
            evidence.update({
                'consistency_gate': {'last': ev['consistency_gate']} if ev.get('consistency_gate') else None,
                'preview_smoke': ev.get('preview_smoke'),
                'behavior_acceptance': {'last': ev['behavior_acceptance']} if ev.get('behavior_acceptance') else None,
                'browser_check': ev.get('browser_check'),
                'product_review': list(ev.get('product_review') or []),
                'visual_qa': ev.get('visual_qa'),
            })
        return build_report(build_id=build_id, artifact_sha256=_checksum(result.repository), result=result,
                            evidence=evidence, quality=quality, security=security, rights=rights,
                            author_models=author_models(gateway))
    except Exception:
        logging.getLogger(__name__).exception('release policy report failed for %s', build_id)
        return None


def consistency_evidence(engine) -> dict | None:
    from .behavior_acceptance import find_in_chain
    from .consistency_gate import ConsistencyGateExecutor
    target = find_in_chain(getattr(engine, 'executor', None), ConsistencyGateExecutor)
    if target is None or not target.enabled:
        return None
    return {'last': target.last_consistency, 'rounds': list(target.consistency_rounds)}
from .modification_engine import CandidateModificationEngine
from .provider_usage import ProviderUsageLedger
from .spec_repository import SpecNotFound

# Order matters: the first failing gate is the one reported as error_code.
GATE_ORDER = ('verification', 'quality', 'security', 'rights')

SPEND_BASIS = ('authorized external-model spend ledger (RoutedModelGateway.state.external_spend_usd): each call '
               'reserves its worst case and is settled down to reported tokens x catalog price when the provider '
               'reports usage; calls without reported usage stay at their worst case. Provider-reported usage is in '
               'provider_usage. A call the provider refused with an HTTP error status (quota, overload, bad key) '
               'is released to zero: it was not served and is not billed')


def _skills_evidence(reviews: list) -> dict:
    from .skill_effect import split_applied
    try:
        return split_applied(reviews, _skills_applied())
    except Exception as exc:  # evidence must never fail a build
        return {'skills_applied': [], 'skills_not_executed': [], 'skills_effect': {},
                'skills_effect_error': type(exc).__name__}


def _skill_loading_evidence(engine) -> dict:
    context = getattr(engine, 'skill_context', None)
    if context is None:           # an engine that did not take part (a game's own agents): said, not left out
        return {'kind': 'not_applicable', 'selections': [], 'rule': 'this engine does not compose prompts from skill_selection'}
    try:
        return context.evidence()
    except Exception as exc:  # evidence must never fail a build
        return {'kind': 'error', 'selections': [], 'error': type(exc).__name__}


def _skills_applied() -> list:
    try:
        from .skills_runtime import registered_skills
        return registered_skills()
    except Exception:  # evidence must never fail a build
        return []


def _said_when_unexplained(fn):
    """warehouse 70: the catch-all code is said, not silent -- an exception type with no code of its own is named in the
    log (the customer reads "something went wrong on our side"; the owner sees which failure it was)."""
    def wrapper(exc: BaseException) -> str:
        code = fn(exc)
        if code == 'worker_exception':
            logging.getLogger(__name__).error('failure_code: %s has no code of its own; reported as worker_exception',
                                              type(exc).__name__)
        return code
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


@_said_when_unexplained
def failure_code(exc: BaseException) -> str:
    """Customer-meaningful error code for an exception that ended a job.

    bld_ccd38bd0 (2026-10-08) stopped on 'external model budget exceeded' and
    was reported as the generic worker_exception ("internal error")."""
    from .game_free.continue_game import Refused as GameAdditionRefused
    if isinstance(exc, GameAdditionRefused):          # an addition to a built game that cannot be made: its message is the customer's
        return 'game_question' if type(exc).__name__ == 'Question' else 'game_addition'
    from .model_gateway import ModelGatewayError, ProviderQuotaUnavailable
    from .model_policy import ModelPolicyViolation
    from .agent_os.recorder import PlanUnavailable, PlanViolation
    from .attempt_ledger import AttemptLedgerUnavailable
    from .build_control import BuildDeadline
    from .verification_verdict import queue_timeouts
    from .site_content.agents import SiteContentInvalid, SiteRenderDefect
    from .build_checkpoint import CheckpointUnusable
    text = str(exc)
    from .capability_executor import CapabilityProviderFailure
    if isinstance(exc, CapabilityProviderFailure):  # a required image the provider refused (quota, safety block, HTTP n): named, not "internal error"
        return 'capability_gate_failed'
    from .game_free.builder import GameArtFailed, GameCodeRejected
    if isinstance(exc, GameArtFailed):              # generated art was on, Google could not draw a picture after one retry, nothing was drawn in code instead (owner 2026-12-21)
        return 'capability_gate_failed'
    if isinstance(exc, GameCodeRejected):          # the free game studio's model returned code the checker refused in every round it was given (2026-12-17, the owner's football game)
        return 'model_game_rejected'
    if isinstance(exc, CheckpointUnusable):        # S4.2: requeued to continue, but its checkpoint cannot be trusted
        return 'checkpoint_unusable'
    from .site_content.page_developer import DesignCeiling
    if isinstance(exc, DesignCeiling):             # the page developer's own ceiling: money or calls, not the content (a SiteContentInvalid by class)
        return 'model_budget_exhausted'
    if isinstance(exc, SiteContentInvalid):        # the model's content document, still invalid after its correction
        return 'site_content_invalid'
    from .site_content.reading import SiteRequestNotRead
    if isinstance(exc, SiteRequestNotRead):        # approved without the site reading: he sends it again (nothing was bought)
        return 'site_request_not_read'
    from .site_content.reading import SiteEngineNotConfigured
    if isinstance(exc, SiteEngineNotConfigured):   # a flag or a setting of ours is missing: nothing was prepared and nothing new bought
        return 'site_engine_not_configured'
    if isinstance(exc, SiteRenderDefect):          # the platform's own render (library, fact sheet, contract)
        return 'site_render_defect'
    if isinstance(exc, (BuildDeadline, *queue_timeouts())):   # the build's own limit, or the queue's as the last resort
        return 'build_timeout'
    if isinstance(exc, AttemptLedgerUnavailable):
        return 'attempt_ledger_unavailable'
    if isinstance(exc, PlanUnavailable):           # our setting or our database, not a step outside the approved plan
        return 'worker_exception'
    if isinstance(exc, PlanViolation):
        return 'plan_violation'
    if isinstance(exc, ProviderQuotaUnavailable):
        return 'provider_quota_exhausted'
    if isinstance(exc, ModelPolicyViolation):
        if 'budget exceeded' in text or 'call limit' in text:
            return 'model_budget_exhausted'
        return 'model_policy_blocked'
    if isinstance(exc, ModelGatewayError) and 'all model routes failed' in text:
        # warehouse 70 (bld_* 2026-11-17, gemini-3.8-flash: "model did not return valid JSON"): every model that was
        # tried answered, but none in the required format. That is not "load or quota", and the customer is told so.
        from .model_gateway import ModelJSONRejected, ModelOutputExhausted
        tried = [k for k in getattr(exc, 'route_failures', ()) if k not in ('skipped', 'budget')]
        # bld_21b7922e (2026-12-13): every route used its whole output allowance and returned no text. Not load, not format.
        # Only when EVERY route failed so: a route skipped or refused by the budget is another cause, and the text says
        # "not load or a usage limit".
        every = tuple(getattr(exc, 'route_failures', ()))
        if every and all(isinstance(k, type) and issubclass(k, ModelOutputExhausted) for k in every):
            return 'model_output_exhausted'
        if tried and all(isinstance(k, type) and issubclass(k, ModelJSONRejected) for k in tried):
            return 'model_bad_output'
        return 'model_unavailable'
    return 'worker_exception'


def _site_route_evidence(engine):
    """The content route's report for a build that raised (site_content_invalid: the problems are in it)."""
    if engine is None:
        return None
    try:
        from .site_content import report
        return report(engine)
    except Exception:  # evidence must never fail a build
        logging.getLogger(__name__).warning('site route evidence failed', exc_info=True)
        return None


def _site_art_evidence(engine):
    """The owner's site-pictures report for a build that raised (law 6): which pictures were made, which failed and why (a hero that was paid and
    then refused says 'charged'), the hero_failed reason and the cost. None when no site art ran. Evidence must never fail a build."""
    if engine is None:
        return None
    try:
        report = getattr(getattr(engine, 'core', engine), 'site_art', None)
        return json.loads(json.dumps(report, default=str)) if report is not None else None
    except Exception:
        logging.getLogger(__name__).warning('site art evidence failed', exc_info=True)
        return None


def _asked_again_evidence(pool, build_id: str) -> dict:
    """{'pictures_asked_again': [...]} when this build continues another one and sent a request whose earlier outcome is unknown once more (it may
    be charged twice); {} otherwise. Evidence never fails a build."""
    if pool is None:
        return {}
    try:
        from .build_checkpoint import picture_build_of
        from .providers.image_provider import PostgresSubmissionJournal, asked_again
        first = picture_build_of(pool, build_id)
        again = [] if first == build_id else asked_again(PostgresSubmissionJournal(pool), build_id=build_id, picture_build_id=first)
        if again:
            logging.getLogger(__name__).warning('PICTURES_ASKED_AGAIN build=%s first=%s: %s', build_id, first, again)
        return {'pictures_asked_again': again} if again else {}
    except Exception as exc:
        logging.getLogger(__name__).warning('asked-again evidence failed', exc_info=True)
        return {'pictures_asked_again': f'not read: {type(exc).__name__}'}


def _request_cut_evidence(prompt):
    """The owner, 2026-11-26: what the build prompt says it cut from the customer's request (discovery.build_prompt),
    for the build evidence; None when nothing was cut. Evidence never fails a build."""
    try:
        from .discovery import request_cut_of
        return request_cut_of(prompt)
    except Exception:  # evidence must never fail a build
        logging.getLogger(__name__).warning('request cut evidence failed', exc_info=True)
        return None


def _report_phase(jobs, build_id: str, phase: str, message: str = '') -> None:
    """M5-UX01: best-effort progress for the creator timeline; never fails a build."""
    timer = getattr(jobs, 'stage_timer', None)      # E13: build_control.StageTimer, never raises
    if timer is not None:
        timer.mark(phase)
    update = getattr(jobs, 'update_phase', None)
    if update is None:
        return
    try:
        update(build_id, phase, message)
    except Exception:
        pass


def provider_usage_evidence(gateway) -> dict:
    """M5 Task 8: provider-reported usage summary for build evidence."""
    spent, calls = spend_snapshot(gateway)
    ledger = getattr(gateway, 'usage', None) if gateway is not None else None
    if isinstance(ledger, ProviderUsageLedger):
        return ledger.summary(authorized_external_calls=calls, authorized_estimate_usd=spent)
    return {
        'usage_events': [], 'request_ids': [], 'input_tokens': None, 'output_tokens': None,
        'cached_tokens': None, 'authorized_external_calls': calls, 'external_usage_records': 0,
        'actual_cost_usd': None if calls else '0',
        'actual_cost_basis': 'NOT_CAPTURED_BY_GATEWAY' if calls else 'NO_EXTERNAL_CALLS',
        'authorized_estimate_usd': str(spent),
        'truth_note': 'this gateway exposes no provider usage ledger; actual cost is unknown when external calls occurred.',
    }


# --------------------------------------------------------------------------
# M1: durable async build
# --------------------------------------------------------------------------

def build_spend(gateway, spent) -> Decimal:
    """The build's provider spend for its evidence: this worker's (`spent`) and, on a recovered build, the metered cost
    the earlier workers' calls left in the ledger (prior_metered) -- the ledger's metered total when every call was
    metered (S4.2, re-review of 73ed4b7). A call with no metered cost adds nothing here, as in the ledger."""
    prior = getattr(gateway, 'prior_metered', None)
    extra = Decimal(str(prior.get('metered_usd') or 0)) if isinstance(prior, dict) else Decimal('0')
    return Decimal(str(spent)) + extra


def spend_snapshot(gateway) -> tuple[Decimal, int]:
    state = getattr(gateway, 'state', None) if gateway is not None else None
    if state is None:
        return Decimal('0'), 0
    spent = getattr(state, 'external_spend_usd', Decimal('0')) or Decimal('0')
    calls = int(getattr(state, 'external_calls', 0) or 0)
    return Decimal(str(spent)), calls


def taxonomy_evidence(engine, *, ready: bool = False) -> dict:
    """C24: the failure taxonomy and first_pass of THIS build, in its evidence, on success and on every failure exit
    (they were recorded only by rehearsals; live builds never reached first_pass_yield).
    #95: first_pass is True only for a build this worker records as release-ready; every failure exit passes
    ready=False, so a failed build is never counted as a first pass whatever the engine says."""
    if engine is None:
        return {'failure_taxonomy': [], 'first_pass': False, 'taxonomy_note': 'the engine was never built'}
    return {'failure_taxonomy': list(getattr(engine, 'failure_taxonomy', None) or []),
            # OMNI_CODEGEN_TOOLS: what the writer ran, saw and spent before round 0; no key when the flag is off. Here because
            # this record is written on success and on every failure exit alike
            **_codegen_tools_evidence(engine),
            'first_pass': bool(ready) and getattr(engine, 'first_pass', None) is True}


def _codegen_tools_evidence(engine) -> dict:
    from .codegen_tools import evidence_of
    return evidence_of(engine)


def _aborted_review_evidence(engine) -> dict:
    """Carry completed static probe records through a terminal exception."""
    executor = getattr(engine, 'executor', None)
    reviews = getattr(executor, 'reviews', None) or ()
    rounds = [{'round': review['round'], 'skill_execution': review['skill_execution']}
              for review in reviews if review.get('skill_execution')]
    from .game_free.picture_returns import evidence as picture_returns_evidence      # what was paid for before the stop; {} on every other build
    from .game_free.kept_answer import evidence as written_anew_evidence
    from .game_free.size_return import evidence as size_return_evidence              # and what the size return paid ({} without phone play)
    from .game_free.buttons import evidence as buttons_evidence
    returns = {**size_return_evidence(engine), **picture_returns_evidence(engine), **buttons_evidence(engine), **written_anew_evidence(engine)}
    if returns:
        return {**returns, **({'product_review_skill_execution': rounds} if rounds else {})}
    return {'product_review_skill_execution': rounds} if rounds else {}


def resolve_billing(subscriptions, *, build_id: str, ready: bool, spent: Decimal, external_calls: int) -> str:
    """READY -> settle(). FAILED -> its credits are released (founder 2026-11-02, DELIVERY-001: a failed stage is
    not charged): release() when no external spend happened, release_failed() -- RELEASED with the real provider
    cost kept on record -- when it did. A failed build is never SETTLED."""
    if ready:
        subscriptions.settle(build_id=build_id, actual_provider_cost_usd=spent)
        return 'settled'
    if spent > 0 or external_calls > 0:
        subscriptions.release_failed(build_id=build_id, actual_provider_cost_usd=spent)
        return 'released'
    subscriptions.release(build_id=build_id)
    return 'released'


def _capability_actual_cost(capability_evidence) -> tuple[Decimal | None, bool]:
    usage = [] if not capability_evidence else list(capability_evidence.get('usage') or [])
    if not usage:
        return Decimal('0'), False
    total = Decimal('0')
    for event in usage:
        raw = event.get('actual_cost_usd')
        if raw is None:
            return None, True
        total += Decimal(str(raw))
    return total, True


def computed_provider_cost(*, llm_actual, gateway_spend: Decimal, prior, capability_evidence,
                           infra_max: Decimal, unpriced_llm_usd: Decimal = Decimal('0')) -> tuple[Decimal | None, dict]:
    """Michael 2026-11-14 (b1): the settlement basis when the provider did not report an actual.

    Before this, a build whose actual was unknown (an image whose provider reports no price, or one model call
    without reported usage) was settled at the whole reservation estimate (~$2), even when the model calls were
    metered at $0.48: four such builds charged the plan $3.66 more than was measured and stopped the next build.
    computed_from_usage = model spend (metered when every call reported usage, otherwise the gateway's spend
    ledger, where a call without reported usage stays at its authorized worst case) + each capability event's
    actual, else its catalog estimate, else its maximum + the infrastructure maximum (still a reserve). It is
    never relabelled as actual (COST_MODEL.md: computed != actual). None when a component has no number at all;
    the caller then settles at the reservation and says so loudly.

    The owner 2026-11-26 and the money review of 00d7404 (B1): a model call whose PRICE is missing keeps its
    authorized stand-in worst case in the gateway ledger, so the computed cost -- and the plan meter it settles --
    is charged that amount (`unpriced_llm_usd` names it; never $0). A capability event with no number is named in
    `cost_data_missing` and adds nothing it does not know. Only liability that cannot be bounded (an earlier worker's
    call with no exposure) still returns None and settles at the reservation."""
    from .provider_contracts import unpriced
    missing = []
    price_missing = []
    if llm_actual is not None:
        llm = Decimal(str(llm_actual))
        llm_basis = 'metered'
    else:
        llm = Decimal(str(gateway_spend))
        llm_basis = 'gateway_spend_ledger'
        if unpriced_llm_usd:      # money review B1: charged at the stand-in worst case, never at $0 -- and named
            price_missing.append(f'model calls without a price: charged at the stand-in worst case {unpriced_llm_usd}')
        if prior:
            llm += Decimal(str(prior.get('metered_usd') or 0)) + Decimal(str(prior.get('unknown_exposure_usd') or 0))
            if prior.get('unknown_calls') and not prior.get('unknown_exposure_usd'):
                missing.append('earlier_worker_unknown_call_without_exposure')
            if prior.get('price_missing_calls'):
                price_missing.append('model calls without a price (earlier worker)')
    cap = Decimal('0')
    usage = [] if not capability_evidence else list(capability_evidence.get('usage') or [])
    for event in usage:
        raw = next((event.get(k) for k in ('actual_cost_usd', 'estimated_cost_usd', 'maximum_cost_usd')
                    if event.get(k) is not None), None)
        if raw is None or (unpriced(event.get('pricing_version')) and event.get('actual_cost_usd') is None):
            price_missing.append(f"capability:{event.get('requirement_id') or event.get('provider') or '?'}")
            continue
        cap += Decimal(str(raw))
    basis = {'basis': 'computed_from_usage', 'llm_usd': str(llm), 'llm_basis': llm_basis,
             'capability_usd': str(cap), 'infrastructure_usd': str(infra_max)}
    if price_missing:
        basis['cost_data_missing'] = price_missing
    if missing:
        return None, {**basis, 'missing': missing}
    return llm + cap + infra_max, basis


def asset_capability_status(plan) -> dict | None:
    """REQUIRED / OPTIONAL / NOT_REQUIRED per asset capability (decision #28)."""
    if plan is None:
        return None
    from .capability_planner import asset_capability_status as _status
    return _status(plan)


def _install_agentic_repair(engine, request) -> bool:
    """CEO order 2026-11-09 (b): the repair model works inside the repository with tools. Founder builds only for
    now (OMNI_AGENTIC_REPAIR=founder, the default); 'all' turns it on for every build, '0' turns it off."""
    import os
    mode = os.getenv('OMNI_AGENTIC_REPAIR', 'founder').strip().lower()
    from .site_content import on_route
    if on_route(engine):
        # the content route repairs the content document, never the HTML; an agent editing the page would be undone
        logging.getLogger(__name__).info('AGENTIC_REPAIR_OFF the content route (site_content) repairs content only')
        return False
    if 'game_state' in vars(engine):       # set on the instance by game_engine; a double's auto attribute is not a game
        # a game is repaired by rewriting its DEFINITION (game_kit/builder.GameRepairer); an agent editing the page would be undone
        logging.getLogger(__name__).info('AGENTIC_REPAIR_OFF a game (canvas_game_v1) is repaired through its definition')
        return False
    if mode in ('0', 'off', 'false', ''):
        return False
    if mode != 'all':
        from .pricing import m5_founder_account
        if not m5_founder_account((request or {}).get('user_id')):
            return False
    repairer = getattr(engine, 'repairer', None)
    gateway = getattr(repairer, 'gateway', None)
    if repairer is None or gateway is None or type(repairer).__name__ == 'AgenticRepairAgent':
        return False
    from .agentic_repair import AgenticRepairAgent
    engine.repairer = AgenticRepairAgent(gateway, fallback=repairer)
    _keep_design(engine, engine.repairer, gateway)
    return True


def _keep_design(engine, agent, gateway) -> None:
    """A free design page (site_content/full_page.py): the repairer is told to keep the design. With
    OMNI_SITE_DESIGN_SAFE_REPAIR=owner (core.design_safe_repair) the first repair round is also the stronger model and
    the repairer's model is shown the screenshots of the version it repairs. Every other build is untouched."""
    core = getattr(engine, 'core', engine)
    if 'full_page' not in vars(core):
        return
    agent.preserve_design = True
    if not vars(core).get('design_safe_repair'):
        return
    from .behavior_acceptance import find_in_chain
    from .brief_judge import web_files
    from .stage_routing import boost_first_repair
    from .visual_qa import VisualQAExecutor
    boosted = boost_first_repair(getattr(gateway, '_inner', gateway))
    core.full_page.record['design_safe_repair'] = {'flag': 'owner', 'first_repair_boosted': boosted}
    visual = find_in_chain(getattr(core, 'executor', None), VisualQAExecutor)
    if visual is None:
        return

    def screenshots(repository):
        shots = visual.last_shots or {}
        if visual.last_shots_repository != web_files(repository):
            return ()
        return tuple(shots[v] for v in ('desktop', 'mobile') if shots.get(v))
    agent.screenshots = screenshots


def _bind_founder_calls(gateway) -> dict:
    """The owner 2026-11-26: a founder build may make up to FOUNDER_SAFETY_CALLS_PER_BUILD model calls (the worker's
    OMNI_EXTERNAL_CALLS_PER_BUILD, 150, is an operator knob for every other build). A gateway that cannot take the
    bound keeps its own limit -- still bounded -- and the evidence and the log say so."""
    from .pricing import FOUNDER_SAFETY_CALLS_PER_BUILD, founder_safety_bounds
    out = {'founder_no_build_limit': True, 'safety_bounds': founder_safety_bounds()}
    bind = getattr(gateway, 'bind_call_limit', None)
    if not callable(bind):
        logging.getLogger(__name__).warning('FOUNDER_CALL_BOUND_NOT_BOUND the gateway has no bind_call_limit; '
                                            'the worker call limit stays')
        return {**out, 'calls_binding': 'NOT_SUPPORTED_BY_GATEWAY'}
    return {**out, **bind(FOUNDER_SAFETY_CALLS_PER_BUILD)}


def bind_founder_change_request(gateway, request: dict) -> dict | None:
    """A change request (modification) has no admission quote: its gateway runs on the worker's
    OMNI_EXTERNAL_BUDGET_USD (0.50 in production, model_budget_binding.worker_env_budget_usd of the builds) and
    OMNI_EXTERNAL_CALLS_PER_BUILD. For the founder account (the owner 2026-11-26) both become the safety bounds;
    every other account keeps the worker's values. Returns the binding evidence, or None when nothing changed."""
    from .pricing import FOUNDER_SAFETY_BUILD_USD, founder_no_build_limit
    if not founder_no_build_limit((request or {}).get('user_id')):
        return None
    if not callable(getattr(gateway, 'bind_budget', None)):
        raise PermissionError('model_budget_unenforceable: gateway cannot bind the founder change-request bound')
    return {'binding': 'founder_safety_bound', **gateway.bind_budget(FOUNDER_SAFETY_BUILD_USD),
            **_bind_founder_calls(gateway)}


def quote_owner_unlimited(request: dict) -> bool:
    """The owner's no-limit rule (2026-11-26) for ONE build. The owner, 2026-11-30: "my user has no limit on builds at all
    ... the limit applies only to you, in your builds". So the default is the rule as it always was (the worker flag and
    the owner's account: normal sessions and games are unbounded). The one exception is a build the nightly self-test
    admitted: its quote carries `nightly_selftest: True`, written by the admission only inside the self-test's container
    (pricing.nightly_selftest_build). That build keeps its $2 per-build budget, the quoted capability ceiling and the
    worker's own call limit, though the long-running worker's flag is on. Nothing else narrows it."""
    from .pricing import founder_no_build_limit
    from .stage_routing import quote_nightly_selftest
    enabled = founder_no_build_limit((request or {}).get('user_id'))
    components = ((request or {}).get('economics_quote') or {}).get('components') or {}
    # review of #645, N-a: read as strictly as the stage plan reads it; a non-boolean marker raises, never reads as "not nightly"
    nightly = quote_nightly_selftest(components)
    return enabled and not nightly


def bind_model_budget_to_reservation(gateway, request: dict) -> dict:
    """Fail closed before paid model calls; reuse the existing gateway budget.

    The durable admission quote is the authority. Cost-class caps additionally
    constrain LIGHT and STANDARD; neither worker environment nor legacy
    requests may enlarge their model-spend authorization.
    """
    from .pricing import CostClass, m5_class_llm_cap

    components = (request.get('economics_quote') or {}).get('components') or {}
    if 'llm_maximum_usd' not in components:
        raise PermissionError('model_budget_missing: legacy request has no authorized LLM budget')
    if not callable(getattr(gateway, 'bind_budget', None)):
        raise PermissionError('model_budget_unenforceable: gateway cannot bind authorization')
    owner_unlimited = quote_owner_unlimited(request)   # an unknown flag value raises here, by name

    try:
        reserved = Decimal(str(components['llm_maximum_usd']))
        if not reserved.is_finite() or reserved < 0:
            raise ValueError('invalid reserved LLM budget')
        class_name = components.get('cost_class')
        from .pricing import m5_founder_account, m5_founder_build_budget
        from .pricing import FOUNDER_SAFETY_BUILD_USD
        founder_test = bool(components.get('founder_test')) and m5_founder_account(request.get('user_id'))
        unlimited = founder_test and owner_unlimited
        if unlimited:      # the owner 2026-11-26: no money limit; the admitted budget up to the safety bound only
            reserved = min(reserved, FOUNDER_SAFETY_BUILD_USD)
        elif founder_test:   # CEO 2026-11-08: the founder's admitted test budget, never above the founder cap
            reserved = min(reserved, m5_founder_build_budget())
        elif class_name in (CostClass.LIGHT.value, CostClass.STANDARD.value):
            reserved = min(reserved, m5_class_llm_cap(class_name))
        elif not class_name:
            # Older quotes with a valid reserved maximum remain supported;
            # they are never allowed to fall back to the worker env budget.
            pass
        out = {'binding': 'bound', **gateway.bind_budget(reserved)}
        if unlimited:
            out.update(_bind_founder_calls(gateway))
        if class_name:
            if not callable(getattr(gateway, 'restrict_to_cost_class', None)):
                raise PermissionError('model_class_unenforceable: gateway lacks class restriction')
            founder = m5_founder_account(request.get('user_id'))
            out['model_allowlist'] = (gateway.restrict_to_cost_class(class_name, unrestricted=True) if founder
                                      else gateway.restrict_to_cost_class(class_name))
        # The owner's per-stage model plan (omni_prod.stage_routing): bound last, after the class restriction has settled
        # which models the gateway holds. None (the normal case) adds nothing to the evidence.
        from .stage_routing import bind as _bind_stage_routing
        staged = _bind_stage_routing(gateway, request.get('user_id'), components)   # the quote: a nightly self-test build takes no plan
        if staged is not None:
            out['stage_routing'] = staged
        return out
    except (ValueError, ArithmeticError) as exc:
        raise PermissionError('invalid model budget authorization') from exc


def build_control_for(jobs, build_id: str, binding: dict | None, *, clock=time.monotonic) -> BuildControl:
    """The owner 2026-12-12: his staged build (the stage plan is bound: `stage_routing` in the budget binding, which only
    stage_routing.bind writes, for OMNI_STAGE_ROUTING=owner and his account) has no time limit to finish, only the progress
    window and the 90-minute ceiling (BuildControl.owner_staged, queueing.OWNER_BUILD_*). The ceiling is per BUILD (the
    owner, 2026-12-12 evening: "2 לכל בניה"): a recovery run gets what is left since the build's first start, read from
    the database; a failed read raises, it is never taken as a fresh 90 minutes. Every other build keeps the 1020 s stop."""
    if (binding or {}).get('stage_routing') is not None:
        return BuildControl.owner_staged(jobs, build_id, clock=clock,
                                         used_seconds=jobs.seconds_since_first_start(build_id))
    return BuildControl(jobs, build_id, clock=clock)


def change_control_for(jobs, modification_id: str, request: dict) -> BuildControl:
    """A change stops at BUILD_STOP_AT_SECONDS. An approved addition to a game of the owner's gets his build limits instead (CLAUDE.md section 6: 90 minutes,
    with the progress window; continue_game.long_road). A change has no checkpoint and is never resumed, so its time starts with this run."""
    from .game_free.continue_game import long_road
    if long_road(request.get('followup'), request.get('user_id')):
        return BuildControl.owner_staged(jobs, modification_id)
    return BuildControl(jobs, modification_id)


def _addition_evidence(exc: BaseException) -> dict:
    """What an addition to a game bought before it ended (continue_game.build puts it on what it raises): the customer reads it on a failed and on a stopped change."""
    got = getattr(exc, 'addition_ending', None)
    return {} if got is None else {'game_addition': got}


def bind_build_difficulty(gateway, binding: dict, pool, build_id: str) -> dict:
    """The owner, 2026-12-07: a `complex` build (the plan's complexity, bound at admission in evidence_json.execution_plan) has
    its code written by the strong model. Reads the stored plan binding, validates the value (an unknown one raises before the
    first paid call) and adds what was bound to the budget binding evidence. Three different answers, never mixed up: a build
    with no pool or no stored plan says `unspecified`; a lookup that FAILED says `lookup_failed` (logged at ERROR, the build goes
    on the station route, and the evidence says it could not read the plan, not that there is none)."""
    binder = getattr(gateway, 'bind_difficulty', None)
    plan, failed = None, False
    if pool is not None:
        try:
            plan = _read_execution_plan(pool, build_id)
        except Exception:
            failed = True
            logging.getLogger(__name__).error('build difficulty unknown: the execution plan of %s could not be read; '
                                              'the build routes on the station', build_id, exc_info=True)
    if failed:
        if callable(binder):
            binder(None)
        return {**binding, 'difficulty': {'complexity': 'lookup_failed', 'strong_model_leads': [
            t for t in ('architecture',) if callable(binder) and gateway._strong_lead_model(t) is not None]}}
    if not callable(binder):
        return {**binding, 'difficulty': {'complexity': (plan or {}).get('complexity') or 'unspecified', 'strong_model_leads': []}}
    return {**binding, 'difficulty': binder((plan or {}).get('complexity'))}


def llm_cap_overage(request: dict, spent) -> dict | None:
    """Soft class cap (CEO 2026-10-19): record how actual model spend compares
    with the class cap; above 2x the cap it is logged as an alert. Never refuses."""
    components = (request.get('economics_quote') or {}).get('components') or {}
    cap = components.get('llm_class_cap_usd')
    if cap in (None, 'None'):
        return None
    from .pricing import llm_overage
    result = llm_overage(spent, cap)
    if result['status'] == 'OVER_2X_CAP':
        logging.getLogger(__name__).warning('LLM_SPEND_ALERT build class=%s spent=%s cap=%s (>2x)',
                                            components.get('cost_class'), result['actual_usd'], result['cap_usd'])
    elif result['status'] == 'OVER_CAP':
        logging.getLogger(__name__).info('llm spend over class cap: class=%s spent=%s cap=%s',
                                         components.get('cost_class'), result['actual_usd'], result['cap_usd'])
    return result


def capability_authorization_ceiling(request: dict) -> Decimal:
    """Ceiling for the external capability stage.

    M5 remediation: when the durable quote carries a component breakdown, the
    capability stage may only spend the capability slice that was priced and
    reserved for it -- never the LLM budget. Legacy quotes without components
    keep the previous behaviour (the reservation amount).
    """
    components = (request.get('economics_quote') or {}).get('components') or {}
    if 'capability_authorization_usd' in components:
        return Decimal(str(components['capability_authorization_usd']))
    return Decimal(str(request.get('authorized_provider_cost_usd', '0.25')))


def _image_retrier(stage, plan, *, build_id, project_id, request, prompt):
    """The one-retry-per-image maker (omni_prod/image_retry), or None when the build cannot make one: the retry is off
    (OMNI_IMAGE_RETRY=0) or the stage has no executor to run it through. Said in the log, never silent."""
    from .image_retry import ImageRetrier, image_retry_enabled
    if not image_retry_enabled():
        logging.getLogger(__name__).warning('IMAGE_RETRY_OFF build=%s OMNI_IMAGE_RETRY=0', build_id)
        return None
    if any(getattr(stage, part, None) is None for part in ('repository', 'executor', 'assignments_resolver')):
        logging.getLogger(__name__).warning('IMAGE_RETRY_UNAVAILABLE build=%s: the capability stage has no executor', build_id)
        return None
    return ImageRetrier(stage=stage, plan=plan, build_id=build_id, project_id=project_id, prompt=prompt,
                        authorized_maximum_usd=capability_ceiling_for(request),
                        store=getattr(stage.executor, 'artifact_store', None))


def capability_ceiling_for(request: dict) -> Decimal:
    """The ceiling the capability stage gets. The owner 2026-11-26: a founder build is not stopped by the quoted
    capability slice (a price that moved between quote and run would block its images); up to the safety bound
    (pricing.FOUNDER_SAFETY_BUILD_USD) instead. Every other build keeps capability_authorization_ceiling exactly."""
    ceiling = capability_authorization_ceiling(request)
    from .pricing import FOUNDER_SAFETY_BUILD_USD
    components = (request.get('economics_quote') or {}).get('components') or {}
    if components.get('founder_test') and quote_owner_unlimited(request):
        return max(ceiling, FOUNDER_SAFETY_BUILD_USD)
    return ceiling


def _unpriced_calls(gateway) -> list:
    """Model calls to a catalog model with no known price (routed_gateway marks them, attempt_ledger.price_unknown):
    they ran, their tokens are recorded, their cost is UNKNOWN; the plan is charged their authorized stand-in worst
    case (money review B1). Decided by the mark, never by "metered is None" (S1): a configured fallback route has no
    catalog price either and keeps its flat per-call authorization as its cost, as before."""
    from .attempt_ledger import price_unknown
    records = getattr(getattr(gateway, 'recorder', None), 'records', None) or []
    return [r for r in records if getattr(r, 'kind', None) == 'provider_call'
            and getattr(r, 'metered_cost_usd', None) is None and (getattr(r, 'authorized_cost_usd', None) or 0) > 0
            and getattr(r, 'provider_reported_cost_usd', None) is None
            and price_unknown(getattr(r, 'selection_reason', None))]


def cost_data_missing(gateway, capability_evidence=None, economics_quote=None) -> list[dict]:
    """The owner 2026-11-26 10:20 UTC: "לא מחייב אם אין לנו את כל הנתונים זה לא אמור כרגע מבחינתנו לכשל בבניה, אבל
    לעדכן". A missing price (or a call whose usage never came back) never fails or refuses a build; every such gap of
    THIS build is named here with what WAS measured (calls, tokens), so it is never read as $0. One row per model,
    capability or infrastructure kind and gap: 'price_missing' (ran, tokens known, no price) or 'usage_not_reported'
    (the provider answered nothing measurable: timeout or unreadable answer; bounded by its authorization)."""
    from .provider_contracts import unpriced
    rows: dict[tuple, dict] = {}
    records = getattr(getattr(gateway, 'recorder', None), 'records', None) or []
    for r in records:
        if getattr(r, 'kind', None) != 'provider_call' or getattr(r, 'metered_cost_usd', None) is not None:
            continue
        if not (getattr(r, 'authorized_cost_usd', None) or 0) > 0 or getattr(r, 'provider_reported_cost_usd', None) is not None:
            continue
        tin, tout = getattr(r, 'input_tokens', None), getattr(r, 'output_tokens', None)
        from .attempt_ledger import price_unknown
        if price_unknown(getattr(r, 'selection_reason', None)):
            gap = 'price_missing'
            why = ('the model has no known price (catalog / source-backed schedule): the tokens are recorded, the cost '
                   'is unknown; the plan is charged the stand-in worst case')
        elif tin is not None or tout is not None:
            gap = 'flat_authorization'
            why = ('a configured route without a catalog price: the tokens are recorded; its cost is its flat per-call '
                   'authorization (OMNI_EXTERNAL_MAX_ESTIMATED_COST_USD_PER_CALL), not a measured price')
        else:
            gap = 'usage_not_reported'
            why = ('the provider reported no usage (a timeout or an unreadable answer): the cost is unknown, bounded '
                   'by the call\'s authorized worst case')
        name = getattr(r, 'model', None) or getattr(r, 'provider', None) or '?'
        row = rows.setdefault(('model', name, gap), {'kind': 'model', 'name': name, 'provider': getattr(r, 'provider', None),
                                                     'gap': gap, 'why': why, 'calls': 0, 'input_tokens': 0,
                                                     'output_tokens': 0, 'tasks': []})
        row['authorized_usd'] = str(Decimal(str(row.get('authorized_usd') or 0))
                                    + Decimal(str(getattr(r, 'authorized_cost_usd', 0) or 0)))
        row['calls'] += 1
        row['input_tokens'] += int(tin or 0)
        row['output_tokens'] += int(tout or 0)
        task = getattr(r, 'task_type', None)
        if task and task not in row['tasks']:
            row['tasks'].append(task)
    components = (economics_quote or {}).get('components') or {}
    admitted = {str(i.get('requirement_id')): i for i in components.get('cost_data_missing') or []
                if i.get('kind') == 'capability' and i.get('requirement_id')}
    for event in list((capability_evidence or {}).get('usage') or []):
        numbers = [event.get(k) for k in ('actual_cost_usd', 'estimated_cost_usd', 'maximum_cost_usd')]
        if not unpriced(event.get('pricing_version')) and any(v is not None for v in numbers):
            continue
        rid = str(event.get('requirement_id') or '')
        name = event.get('capability_key') or (admitted.get(rid) or {}).get('name') or rid or event.get('provider') or '?'
        row = rows.setdefault(('capability', rid or name, 'price_missing'), {
            'kind': 'capability', 'name': name, 'requirement_id': rid or None, 'provider': event.get('provider'),
            'gap': 'price_missing', 'why': 'the provider is configured without a price: it ran, its cost is unknown',
            'events': 0})
        row['events'] += 1
    for item in components.get('cost_data_missing') or []:       # admitted unpriced, whether or not it ran
        ident = item.get('requirement_id') or item.get('name')
        key = (item.get('kind'), ident, item.get('gap'))
        if key not in rows:
            rows[key] = {**item, 'source': 'admission quote', **({'events': 0} if item.get('kind') == 'capability' else {})}
    return sorted(rows.values(), key=lambda r: (str(r.get('kind')), str(r.get('name')), str(r.get('gap'))))


def metered_llm_cost(gateway, external_calls: int) -> tuple[Decimal | None, dict]:
    """Exact model cost from usage: each external call's metered cost
    (provider-reported tokens x the catalog price of that model, recorded with
    the catalog version) or 0 for a call the provider refused. If any
    authorized external call has no metered cost (timeout without usage, model
    without a catalog price) the cost is UNKNOWN and None is returned: unknown
    pricing never silently becomes zero, and settlement keeps the explicit
    conservative policy (the reservation)."""
    records = [r for r in (getattr(getattr(gateway, 'recorder', None), 'records', None) or [])
               if getattr(r, 'kind', None) == 'provider_call' and (getattr(r, 'authorized_cost_usd', None) or 0) > 0]
    versions = sorted({r.price_catalog_version for r in records if getattr(r, 'price_catalog_version', None)})
    basis = {'llm': 'METERED_USAGE_X_PRICE_CATALOG', 'price_catalog_versions': versions,
             'external_calls': external_calls, 'metered_records': len(records)}
    if len(records) != external_calls or not versions:
        basis['llm'] = 'UNKNOWN_CALLS_WITHOUT_METERING'
        return None, basis
    if any(getattr(r, 'metered_cost_usd', None) is None for r in records):
        basis['llm'] = 'UNKNOWN_USAGE_NOT_REPORTED'
        return None, basis
    total = sum((Decimal(str(r.metered_cost_usd)) for r in records), Decimal('0'))
    basis['metered_usd'] = str(total)
    return total, basis


def prior_worker_metered_cost(pool, build_id: str) -> dict | None:
    """Metered model cost already recorded for this build by an earlier
    (lost) worker. None when nothing was recorded. `unknown` counts served
    calls without metered cost; the call in flight at the moment of a crash
    never reached the ledger and cannot be counted."""
    from .attempt_ledger import PRICE_UNKNOWN_MARK
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT count(*), COALESCE(sum(metered_cost_usd), 0), "
                "count(*) FILTER (WHERE metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown') "
                "                 AND COALESCE(authorized_cost_usd, 0) > 0), "
                "COALESCE(sum(authorized_cost_usd) FILTER (WHERE metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown')), 0), "
                # money review S1: a price-unknown call is named by its mark (it is charged its stand-in exposure,
                # like any unmetered call above); a fallback route without a catalog price is not one of them
                "count(*) FILTER (WHERE metered_cost_usd IS NULL AND selection_reason LIKE %s) "
                "FROM task_attempts WHERE build_id = %s AND kind = 'provider_call'",
                ('%' + PRICE_UNKNOWN_MARK + '%', build_id)).fetchone()
    except Exception:
        logging.getLogger(__name__).warning('prior attempt lookup failed for %s', build_id, exc_info=True)
        return None
    if not row or not row[0]:
        return None
    # unknown_calls includes the call that was in flight when the worker died
    # (write-ahead row still 'unknown'): its cost is unknown, bounded by its
    # authorization (unknown_exposure_usd) -- never counted as zero or exact.
    return {'calls': int(row[0]), 'metered_usd': Decimal(str(row[1])), 'unknown_calls': int(row[2]),
            'unknown_exposure_usd': Decimal(str(row[3] if len(row) > 3 else 0)),
            'price_missing_calls': int(row[4] if len(row) > 4 else 0)}


def resolve_m5_billing(
    subscriptions, *, build_id: str, ready: bool, gateway, capability_evidence, economics_quote: dict | None,
) -> tuple[str, dict, Decimal | None]:
    """Truth-preserving M5 settlement.

    RoutedModelGateway exposes an authorized estimate ledger, not provider-reported
    usage, so any external model call makes the overall actual provider cost unknown
    unless a later normalized usage adapter supplies it. Capability-provider events,
    by contrast, may carry real actual cost. Unknown actuals remain NULL and settle
    against the conservative reservation rather than being relabelled as actual.
    """
    _, external_calls = spend_snapshot(gateway)
    capability_actual, capability_activity = _capability_actual_cost(capability_evidence)
    prior = getattr(gateway, 'prior_metered', None)
    prior = prior if isinstance(prior, dict) else None
    # A lost worker may have contacted a provider without reporting usage.
    # UNKNOWN is outstanding liability, never proof of zero spend.
    paid_activity = external_calls > 0 or capability_activity or bool(
        prior and (prior.get('calls', 0) or prior.get('unknown_calls', 0) or prior['metered_usd'] > 0))
    if not ready and not paid_activity:
        subscriptions.release(build_id=build_id)
        return 'released', {'action': 'released'}, None

    # M5 Task 8: model spend is actual only when every authorized external call
    # left a provider-reported cost. Otherwise it stays unknown (NULL); the
    # authorized estimate is never relabelled as actual.
    cost_basis = {'llm': 'NO_EXTERNAL_CALLS'}
    if external_calls == 0:
        llm_actual = Decimal('0')
    else:
        ledger = getattr(gateway, 'usage', None)
        llm_actual = (ledger.actual_external_cost_usd(authorized_external_calls=external_calls)
                      if isinstance(ledger, ProviderUsageLedger) else None)
        cost_basis = {'llm': 'PROVIDER_REPORTED'}
        if llm_actual is None:
            # Autonomous completion §3: usage x versioned price catalog when
            # every external call left reported usage (or was refused, = 0).
            llm_actual, cost_basis = metered_llm_cost(gateway, external_calls)
    if prior:
        cost_basis = {**cost_basis, 'earlier_workers': {k: str(v) for k, v in prior.items()}}
        llm_actual = (None if llm_actual is None or prior['unknown_calls'] or prior.get('price_missing_calls')
                      else llm_actual + prior['metered_usd'])
    # The owner 2026-11-26: every gap is named; a build with one is never "actual" (an unpriced part is not $0).
    gaps = cost_data_missing(gateway, capability_evidence, economics_quote)
    unpriced_llm = sum((Decimal(str(r.authorized_cost_usd)) for r in _unpriced_calls(gateway)), Decimal('0'))
    quote = dict(economics_quote or {})
    # Generated-app/platform infrastructure is reserved at its conservative
    # maximum; no provider reports its actual per-build cost, so any non-zero
    # infrastructure maximum leaves the total actual unknown (NULL).
    infra_max = Decimal(str(quote.get('infrastructure_maximum_usd', '0') or '0'))
    infra_actual = Decimal('0') if infra_max == 0 else None
    actual = (None if llm_actual is None or capability_actual is None or infra_actual is None
              else llm_actual + capability_actual + infra_actual)
    if gaps:
        actual = None
    computed = None
    computed_basis = {}
    if actual is None:
        gateway_spend, _ = spend_snapshot(gateway)
        computed, computed_basis = computed_provider_cost(
            llm_actual=llm_actual, gateway_spend=gateway_spend, prior=prior,
            capability_evidence=capability_evidence, infra_max=infra_max, unpriced_llm_usd=unpriced_llm)
        cost_basis = {**cost_basis, 'settlement': computed_basis}
        reserved_total = quote.get('total_authorized_variable_usd')
        if computed is not None and unpriced_llm > 0 and reserved_total not in (None, '', 'None') \
                and computed > Decimal(str(reserved_total)):
            # money review B1: the stand-in is charged, but never above what this build reserved
            computed = Decimal(str(reserved_total))
            cost_basis['settlement'] = {**computed_basis, 'capped_at_reservation': str(computed)}
        if computed is None:
            # Fails loudly, never silently: the reservation is the only number left, and the log and the evidence
            # name the component that had none.
            logging.getLogger(__name__).error('SETTLEMENT_WITHOUT_MEASUREMENT build=%s missing=%s; settled at the '
                                              'reservation', build_id, computed_basis.get('missing'))
    revenue_raw = quote.get('revenue_usd')
    # Gross contribution is only computed when all non-provider variable cost
    # inputs are known. A non-zero infrastructure maximum is still a reserve,
    # not an actual, so suppress contribution rather than fabricate precision.
    revenue = None if revenue_raw is None or infra_max != 0 else Decimal(str(revenue_raw))
    # What this build cost us, recorded at the source (the owner 2026-11-26, cost data "מבחינתנו"): the actual, else
    # the computed measured part, never the reservation as a cost; the model part goes to build_jobs.ai_cost.
    record = {
        'total_usd': str(actual) if actual is not None else (str(computed) if computed is not None else None),
        'basis': 'ACTUAL' if actual is not None else ('COMPUTED_FROM_USAGE' if computed is not None
                                                      else 'CONSERVATIVE_RESERVATION'),
        'llm_usd': (str(llm_actual) if actual is not None else computed_basis.get('llm_usd')),
        'llm_basis': cost_basis.get('llm'), 'capability_usd': (str(capability_actual) if actual is not None
                                                               else computed_basis.get('capability_usd')),
        'infrastructure_usd': str(infra_max), 'external_model_calls': external_calls,
        'unpriced_model_calls': len(_unpriced_calls(gateway)), 'cost_data_missing': gaps,
        # money review B1: what is KNOWN, and the stand-in charged for calls whose price is missing (not a price)
        'stand_in_usd': str(unpriced_llm),
        'llm_known_usd': (str(llm_actual) if actual is not None else
                          (str(Decimal(str(computed_basis['llm_usd'])) - unpriced_llm)
                           if computed_basis.get('llm_usd') is not None else None)),
        'complete': actual is not None or (computed is not None and not gaps),
        'bounds_near': list(getattr(gateway, 'near_bounds', None) or []),
    }
    if not ready:
        # Founder 2026-11-02 (DELIVERY-001): a failed build releases its credits; the provider cost it really incurred
        # stays on record (reservation + plan provider-spend meter), it is never SETTLED to the customer.
        released = subscriptions.release_failed(build_id=build_id, actual_provider_cost_usd=actual,
                                                **({'computed_provider_cost_usd': computed} if computed is not None else {}))
        evidence = {'action': 'released_failed', 'cost_basis': cost_basis}
        if released:
            evidence.update(released)
        evidence['cost_record'] = record
        return 'released', evidence, actual
    settlement = subscriptions.settle(
        build_id=build_id, actual_provider_cost_usd=actual,
        **({'computed_provider_cost_usd': computed} if computed is not None else {}),
        revenue_usd=revenue, infra_cost_usd=Decimal('0'),
    )
    evidence = {'action': 'settled', 'cost_basis': cost_basis}
    if settlement:
        evidence.update(settlement)
    evidence['cost_record'] = record
    return 'settled', evidence, actual


def _evidence_gaps(settlement_evidence, gateway, capability_evidence, economics_quote) -> list:
    """The build evidence's top-level cost_data_missing: the settlement's own list when it made one, else measured now."""
    record = settlement_evidence.get('cost_record') if isinstance(settlement_evidence, dict) else None
    if isinstance(record, dict) and 'cost_data_missing' in record:
        return record['cost_data_missing']
    return cost_data_missing(gateway, capability_evidence, economics_quote)


def recorded_ai_cost(settlement_evidence) -> Decimal | str | None:
    """build_jobs.ai_cost (migration 004; never written before 2026-11-26): the model spend of the build as measured --
    metered or computed, never the reservation and never a stand-in for a model without a price. None when nothing
    was measured: the column is then left as it is and the evidence says why (cost_record.basis)."""
    record = (settlement_evidence or {}).get('cost_record') if isinstance(settlement_evidence, dict) else None
    raw = (record or {}).get('llm_usd')
    if raw in (None, '', 'None'):
        return None
    if Decimal(str((record or {}).get('stand_in_usd') or 0)) > 0:
        # money review B1 + migration 048 (the owner 2026-11-26): a build with an unpriced call has no known model
        # cost -- written as NULL (unknown); the evidence keeps llm_known_usd and stand_in_usd
        from .job_repository import UNKNOWN_COST
        return UNKNOWN_COST
    try:
        value = Decimal(str(raw))
    except ArithmeticError:
        return None
    return value if value.is_finite() and value >= 0 else None


_FOUNDER_DRAFT_CODES = frozenset({'verification_failed', 'quality_gate_failed', 'preview_not_ready',
                                  'release_policy_failed', 'capability_gate_failed'})


def _founder_draft_allowed(request, error_code) -> bool:
    """Founder-only draft version of a failed build (CEO 2026-11-08). Never for a security finding."""
    import os
    if os.getenv('OMNI_FOUNDER_DRAFT_VERSIONS', '1') == '0' or error_code not in _FOUNDER_DRAFT_CODES:
        return False
    from .pricing import m5_founder_account
    return bool(m5_founder_account((request or {}).get('user_id')))


def _version_message(build_id: str, founder_draft: bool, banner: str | None = None) -> str:
    if founder_draft:
        return f'148AI DRAFT (failed checks, founder preview only) build {build_id}'
    if banner:
        # Michael 2026-11-10 condition 1: a critical gate in quarantine is visible on the version, never silent.
        return f'148AI PREVIEW ONLY build {build_id} — {banner}'
    return f'148AI async live build {build_id}'


# 78: the preview smoke's verdicts for "the server answered, but GET / is not a real interface". The smoke script
# itself is a frozen gate input (pipeline_identity, smoke/t4 evidence), so the words are fixed HERE, not in it.
_EMPTY_UI = re.compile(r'returned a placeholder page|did not return an HTML page')
EMPTY_UI_PREFIX = 'the app started but the generated interface is empty'
_CONTROL_KINDS = (('form', ('<form',)), ('input', ('<input', '<select', '<textarea', "createelement('input", 'createelement("input')),
                  ('button', ('<button', "createelement('button", 'createelement("button')),
                  ('table', ('<table', "createelement('table", 'createelement("table')))


def _missing_controls(repository) -> list[str]:
    """Kinds of control none of the generated files contains (a proxy for the served page, read from the code)."""
    try:
        text = ' '.join(str(v) for k, v in dict(repository or {}).items()
                        if str(k).endswith(('.py', '.html', '.js', '.htm'))).lower()
    except (TypeError, ValueError):
        return []
    if not text:
        return []
    return [k for k, tags in _CONTROL_KINDS if not any(t in text for t in tags)]


def evaluate_release_gates(*, result, quality, security, rights) -> tuple[bool, str | None, str | None]:
    if result.status != 'ready' or not result.report.passed:
        from .dependency_policy import UNSUPPORTED_DEPENDENCY
        from .quality_gate import QUALITY_FAILURE_ID
        report_failures = tuple(getattr(result.report, 'failures', ()) or ())
        from .preview_smoke import PREVIEW_FAILURE_ID
        if report_failures and all(getattr(f, 'acceptance_id', None) == PREVIEW_FAILURE_ID for f in report_failures):
            # Every acceptance check passed; the product would not start for preview.
            if all(_EMPTY_UI.search(str(getattr(f, 'message', ''))) for f in report_failures):
                # 78 (Michael 2026-11-11): the app STARTED and served an empty page -- never "did not start". Same
                # code (same step); the right words, and what the generated code lacks.
                missing = _missing_controls(getattr(result, 'repository', None))
                return False, 'preview_not_ready', (
                    f'{EMPTY_UI_PREFIX} (missing: {",".join(missing) if missing else "content"}): '
                    + '; '.join(f.message for f in report_failures))[:2000]
            return False, 'preview_not_ready', ('the product passed its checks but did not start for preview '
                                                'after repair: ' + '; '.join(f.message for f in report_failures))[:2000]
        if report_failures and all(getattr(f, 'acceptance_id', None) == QUALITY_FAILURE_ID for f in report_failures):
            # Every acceptance check passed; only the quality bar was missed
            # after the repair rounds.
            return False, 'quality_gate_failed', (
                f'quality score {quality.score} below minimum {quality.minimum_score} after repair: '
                + '; '.join(f.message for f in report_failures))[:2000]
        unsupported = [f for f in getattr(result.report, 'failures', ()) or ()
                       if getattr(f, 'acceptance_id', None) == UNSUPPORTED_DEPENDENCY]
        if unsupported:
            return False, 'unsupported_dependency', unsupported[0].message[:2000]
        out_of_time = getattr(result, 'stop_reason', '') == 'time_budget'
        no_repair_model = getattr(result, 'stop_reason', '') == 'repair_model_unavailable'
        platform_defect = getattr(result, 'stop_reason', '') in ('platform_render_defect', 'unowned_finding')
        page_ceiling = {'design_cost_ceiling': 'cost', 'design_call_ceiling': 'call'}.get(getattr(result, 'stop_reason', ''))
        content_refused = getattr(result, 'stop_reason', '') == 'site_content_invalid'
        head = (
            f'build did not pass sandbox verification after {getattr(result, "repair_rounds", "?")} repair round(s)'
            + (' (stopped repairing: the build was out of time)' if out_of_time else '')
            + (' (stopped repairing: no model returned a valid repair)' if no_repair_model else '')
            + (' (stopped repairing: the failure is in the platform\'s own page renderer, not in the written content; '
               'no repair model was asked to fix it)' if platform_defect else '')
            + (' (stopped repairing: the repair model\'s rewrite of the copy was refused by the content checks)'
               if content_refused else '')
            + (f' (stopped repairing: the page developer reached its {page_ceiling} ceiling for one build; its content was not '
               'refused)' if page_ceiling else ''))
        # Name what still failed (the UI shows this under technical details): the KEPT version's full list, lowest
        # stage first, and what does not fit is counted, never dropped (bld_cb2d1b90a90f430c98603d14f8afa1a8: the first
        # four items were kept, the fifth -- the ALSO_FAILING line that carried VISUAL, the real blocker -- was cut).
        from .verification_group import failure_list, kept_failures
        last = failure_list(kept_failures(result), 2000 - len(head) - len('; still failing: '))
        return False, 'verification_failed', (head + (f'; still failing: {last}' if last else ''))[:2000]
    if not quality.passed:
        blockers = '; '.join(getattr(quality, 'blockers', ()) or ()) or 'no blocker detail'
        return False, 'quality_gate_failed', (
            f'quality score {quality.score} below minimum {quality.minimum_score} ({blockers})')
    if not security.passed:
        return False, 'security_gate_failed', f'hostile repository scan: {len(security.findings)} finding(s)'
    if not rights.publish_allowed:
        status = getattr(rights.status, 'value', rights.status)
        return False, 'rights_gate_not_clear', (
            f'rights status {status}: the version was committed, but it is not releasable until rights '
            'evidence is added or the original alternative is used')
    return True, None, None


def _rights_evidence_from_dicts(items) -> tuple:
    from .rights_ip import RightKind, RightsEvidence
    out = []
    for item in items or ():
        if isinstance(item, RightsEvidence):
            out.append(item)
            continue
        out.append(RightsEvidence(
            id=str(item['id']), right_kind=RightKind(item['right_kind']), subject=str(item['subject']),
            evidence_type=str(item['evidence_type']), scope=str(item['scope']),
            source_reference=str(item.get('source_reference', '')), verified=bool(item.get('verified', False)),
        ))
    return tuple(out)


class BuildNotFound(RuntimeError):
    """The worker was asked to run a build its database does not have (error_code build_not_found)."""


BUILD_NOT_FOUND = 'build_not_found'


def install_build_rescue(engine, request) -> bool:
    """OMNI_BUILD_RESCUE=owner (the owner's build bld_590d9bc2, 2026-12-14), for his account only; 'off' (the default)
    installs nothing and an unknown value raises (pricing.build_rescue). Images whose marker the model built at run time
    reach the page (generated_images.enable_rescue), and the repair loop changes target (autonomous_core)."""
    from .pricing import build_rescue
    if not build_rescue((request or {}).get('user_id')):
        return False
    from .generated_images import enable_rescue
    core = getattr(engine, 'core', engine)
    core.repair_strategy = True
    core.build_rescue = {'flag': 'owner', 'images': enable_rescue(engine)}
    return True


def install_repair_strategy(engine, request) -> bool:
    """OMNI_REPAIR_STRATEGY (pricing.repair_strategy; V10 task 1): the repair loop's change of target and its stable
    failure identity, for the owner's account by default ('all' reaches every account when the owner turns it on). It
    decides the loop's own switch and is the last word on it: it runs after install_build_rescue, and with the flag
    'off' (or an account it does not reach) it clears the switch that install_build_rescue set, so OMNI_REPAIR_STRATEGY=off
    is a real kill switch even with OMNI_BUILD_RESCUE=owner (review of #816). The owner's image rescue and phone-pattern
    fix stay behind OMNI_BUILD_RESCUE=owner. An invalid flag value raises: the build fails loudly, never silently
    runs without the switch."""
    from .pricing import repair_strategy
    core = getattr(engine, 'core', engine)
    if not repair_strategy((request or {}).get('user_id')):
        core.__dict__.pop('repair_strategy', None)
        return False
    core.repair_strategy = True
    return True


def repair_strategy_evidence(engine) -> dict | None:
    """The build's `repair_strategy` evidence: the switch events of the loop (empty list = installed, never needed), or
    None when the loop had no strategy switch installed."""
    own = getattr(getattr(engine, 'core', engine), '__dict__', {})
    if not own.get('repair_strategy'):
        return None
    return {'events': [dict(e) for e in (own.get('repair_strategy_events') or [])]}


def build_rescue_evidence(engine) -> dict | None:
    """The build's `build_rescue` evidence (install_build_rescue), or None when it was not installed."""
    own = getattr(getattr(engine, 'core', engine), '__dict__', {})      # set by install_build_rescue, never delegated
    rescue = own.get('build_rescue')
    if rescue is None:
        return None
    return {**rescue, 'repair_strategy': list(own.get('repair_strategy_events') or [])}


def _fail_build_not_found(jobs, platform, build_id: str, exc: Exception) -> bool:
    """Log the miss; if the build's job row exists (its request or reservation row is what is missing), mark it
    FAILED with build_not_found and release its credits. Returns whether a row was marked."""
    log = logging.getLogger(__name__)
    log.error('build %s: NOT FOUND in this worker\'s database (%s); failing it, not dropping it -- check that the '
              'worker and the web use the same OMNI_DATABASE_URL', build_id, exc)
    marked = False
    try:
        marked = bool(jobs.transition(
            build_id=build_id, expected=BuildStatus.QUEUED, target=BuildStatus.FAILED, error_code=BUILD_NOT_FOUND,
            error_message=(f"The build could not be started: the build worker did not find build {build_id} "
                           f"or its request in its database ({exc})")[:2000]))
    except Exception:
        log.error('build %s: could not mark it FAILED (%s)', build_id, BUILD_NOT_FOUND, exc_info=True)
    if marked:
        try:
            platform.subscriptions.release(build_id=build_id)
        except Exception:
            log.error('build %s: credits not released after %s', build_id, BUILD_NOT_FOUND, exc_info=True)
    else:
        log.error('build %s: no QUEUED job row here either -- nothing could be marked; the job fails', build_id)
    return marked


def _project_deleted(jobs, job_id: str) -> bool:
    """Before a claim: a queued job of a deleted project is cancelled by its repository and is not run. A repository
    double without this check (the tests of the worker's stages) has no projects to ask about."""
    check = getattr(jobs, 'cancel_if_project_deleted', None)
    return callable(check) and check(job_id) == 'cancelled'


def _run_live_build_job(build_id: str, *, jobs, platform, workspace, components_factory,
                        quality_fn, security_fn, min_quality: int = 80, preflight=None,
                        capability_stage=None, infrastructure_stage=None,
                        infrastructure_environment: str = 'preview', spec_repo=None, agent_recorder=None,
                        attempt_pool=None) -> str | None:
    """Returns the terminal BuildStatus value written, or None if nothing was
    done (already claimed by another delivery). An unknown build id raises
    BuildNotFound after marking the build FAILED (build_not_found) where it can."""
    try:
        request = jobs.get_request(build_id)
    except KeyError as exc:
        # 2026-10-29 (production): two builds ended here in ~2.5 s as "Job OK" with no write and no log -- the worker
        # read a different database than the web -- and stayed QUEUED in the web's database for ever. A build this
        # worker cannot find fails LOUDLY: logged, marked FAILED where its job row exists, and the job raises.
        _fail_build_not_found(jobs, platform, build_id, exc)
        raise BuildNotFound(f'build {build_id} not found in this worker\'s database: {exc}') from exc
    if _project_deleted(jobs, build_id):
        platform.subscriptions.release(build_id=build_id)
        return None
    if not jobs.transition(build_id=build_id, expected=BuildStatus.QUEUED, target=BuildStatus.RUNNING):
        # Duplicate delivery / already handled: an idempotent no-op that must NOT fail a build another delivery is
        # running -- but never silent.
        logging.getLogger(__name__).warning('build %s: not claimed (not QUEUED any more): duplicate delivery or '
                                            'already handled -- nothing done', build_id)
        return None
    from .build_control import StageTimer
    from .metrics import model_call_evidence
    stage_timer = StageTimer(jobs, build_id)            # E13: time per stage and the queue wait, evidence only
    beat = getattr(jobs, 'checkpoint', None)
    if callable(beat):  # crash recovery: the heartbeat starts at the claim
        try:
            beat(build_id)
        except Exception:
            logging.getLogger(__name__).warning('first heartbeat failed for %s', build_id, exc_info=True)
    stage_timer.read_build()                            # after the heartbeat: the read can take seconds

    subscriptions = platform.subscriptions
    internal_project_id = request['internal_project_id']
    markets = tuple(request.get('target_markets') or ()) or ('US', 'EU', 'IL')
    contract_data = request.get('build_contract')
    build_contract = None
    contract_evidence = {
        'id': request.get('build_contract_id'),
        'fingerprint': request.get('build_contract_fingerprint'),
        'binding': request.get('build_contract_binding') or 'LEGACY_UNBOUND',
    }
    if contract_data is not None:
        build_contract = BuildContract.from_dict(contract_data)
        if build_contract.status != BuildContractStatus.READY:
            raise RuntimeError('bound build contract is not READY')
        if not build_contract.verify_fingerprint():
            raise RuntimeError('bound build contract fingerprint is invalid')
        if request.get('public_project_id') and build_contract.project_id != request.get('public_project_id'):
            raise RuntimeError('bound build contract project mismatch')
        prompt = build_contract.prompt
    else:
        prompt = request['prompt']
    meaning = None

    gateway = None
    engine = None
    version_id = None
    artifact_key = None
    memory_evidence: dict = {}
    capability_evidence = None
    infrastructure_evidence = None
    model_budget_binding = None
    # S4.2: the janitor's recovery record or an explicitly approved source checkpoint, and this run's checkpoint writer.
    # Terminal evidence carries the source ID with the checkpoint so a later retry can still validate its object prefix.
    from . import build_checkpoint
    from .agent_os.recorder import plan_evidence
    claim = recorded = recovery_evidence = checkpoints = None

    def carried_evidence() -> dict:
        last = checkpoints.last if checkpoints is not None and checkpoints.last is not None else recorded
        checkpoint_build_id = (build_id if checkpoints is not None and checkpoints.last is not None
                               else (claim or {}).get('checkpoint_build_id') or build_id)
        return {'recovery': recovery_evidence, 'checkpoint': last, 'checkpoint_build_id': checkpoint_build_id,
                'stage_timing': stage_timer.evidence(partial=bool(recovery_evidence)),
                'model_calls': model_call_evidence(gateway),       # E13: model time, attempts, cache; never raises
                'media_calls': media_timing.evidence(gateway),     # E13: picture, clip and music time; never raises
                'codegen_tools': build_checkpoint.codegen_tools_of(claim),
                'checkpoint_errors': (checkpoints.errors or None) if checkpoints is not None else None}
    jobs = build_checkpoint.CarryEvidence(jobs, carried_evidence)
    jobs.stage_timer = stage_timer                      # read by _report_phase

    try:
        if preflight is not None:
            preflight()
        if attempt_pool is not None:
            claim = build_checkpoint.read_claim(attempt_pool, build_id)
            recovery_evidence = claim.get('recovery')
            fence = getattr(jobs, 'fence', None)
            if callable(fence):           # this run's transitions and heartbeats change the row only in its epoch
                fence(build_id, claim['epoch'])
            # ...and its settlement or release too (re-review of 73ed4b7): a stale epoch raises StaleWorker
            subscriptions = build_checkpoint.FencedBilling(subscriptions, claim['epoch'])
        _report_phase(jobs, build_id, 'PLANNING', 'validating the build contract and product plan')
        # OMNI_RIGHTS_BY_MEANING (rights_product.py): the rights decision recorded before this build was admitted; None with the flag off or on a row without one. A row that
        # carries the decision of another request raises here, before anything is paid for. The request stays as it is written: the models get the decision beside it.
        from . import rights_product
        meaning = rights_product.for_worker(request, prompt, project_key=internal_project_id, store=getattr(workspace, 'storage', None))
        # project memory (M2): an unknown OMNI_PROJECT_MEMORY value raises here and the build ends FAILED, loudly. `record`
        # (and `inject`, which is `record` until M3/M4) stores the digest's sha256, size and sections, never its text.
        # The pair is the one on THIS request row: no public id (an unbound request) means no digest.
        from .conversation.memory import effective_project_memory_mode
        memory_evidence = _project_memory_evidence(
            effective_project_memory_mode(request.get('user_id')), attempt_pool or getattr(workspace, 'pool', None), subject=build_id,
            internal_key=internal_project_id, public_id=request.get('public_project_id'),
            contract_id=request.get('build_contract_id'))
        # M5 Task 6: a contract-bound product cannot become READY without its
        # required generated-app infrastructure. Checked before any paid model
        # generation so a missing binding never burns provider budget.
        if infrastructure_stage is not None and build_contract is not None:
            _report_phase(jobs, build_id, 'INFRASTRUCTURE', 'provisioning and verifying app infrastructure')
            infrastructure_evidence = infrastructure_stage.require_ready(
                build_contract, tenant_id=str(request['user_id']),
                project_id=build_contract.project_id, environment=infrastructure_environment,
            )
        stage_timer.mark('ASSEMBLING')                  # E05: a stage of the evidence only (build_stages), never a customer phase
        brain = platform.brain.decide(prompt, target_markets=markets)
        capability_plan = build_contract.capability_plan if build_contract is not None else getattr(brain, 'capabilities', None)
        if capability_stage is not None and capability_plan is None:
            raise RuntimeError('capability stage requires a bound or planned capability plan')
        if meaning is None:
            rights = platform.rights.assess(
                prompt, target_markets=markets,
                evidence=_rights_evidence_from_dicts(request.get('rights_evidence')),
                synthetic_person_media=bool(brain.rights.required_disclosures),
            )
        else:                                           # the recorded decision, not a second judgement of the same text
            rights = meaning.assessment(prompt, markets=markets, synthetic_person_media=bool(brain.rights.required_disclosures),
                                        evidence=_rights_evidence_from_dicts(rights_product.without_item(request.get('rights_evidence'))))
        engine, gateway = components_factory()
        media_timing.watch(gateway, capability_stage)          # E13: time only
        if meaning is not None:
            meaning.tell(gateway)                       # every model of this build gets the facts beside the request
            meaning.watch_pictures(engine, capability_stage, gateway)      # a picture's description that names what belongs to somebody else goes back once
        # The content-document route (omni_prod/site_content; OMNI_SITE_LIBRARY, off by default): decided on every
        # build, logged and kept for the evidence; on the route it replaces the architect, generator and repairer --
        # before any install below wraps the architect.
        from . import site_content
        site_content.install(engine, prompt=prompt, gateway=gateway, request=request)
        if getattr(agent_recorder, 'enforce', False) and site_content.on_route(engine):
            # the plan's stages are the code builder's; a site of the section library keeps its own route and says so
            agent_recorder.stand_down('the section library route builds this site; the plan drives the code builder only')
        from .uploaded_assets import install as install_uploaded_assets
        install_uploaded_assets(engine,prompt=prompt,pool=attempt_pool,store=getattr(workspace,'storage',None),
                                project_id=request.get('public_project_id'),account_id=str(request['user_id']))
        # 2026-11-30: the logo the customer chose in the chat (logo_picker): its kit's files and markers, by the brief's own hash
        from .logo_picker import install as install_logo_kit
        install_logo_kit(engine, prompt=prompt, store=getattr(workspace, 'storage', None),
                         project_id=request.get('public_project_id'), account_id=str(request['user_id']))
        # CEO 2026-11-09: Hebrew/Arabic pages are right-to-left by construction (after the logo transform).
        from .page_locale import install as install_page_locale
        install_page_locale(engine, prompt)
        # 2026-11-19: SHARE failed on every production build with the rule in the spec -- the platform writes og tags
        from .share_preview import install as install_share_preview
        install_share_preview(engine)
        # bld_cb2d1b90 (2026-11-24): left:-9999px made a right-to-left page 9999px wide in every round. The hiding idiom
        # is rewritten to the platform's visually-hidden rule after generation and every repair (omni_prod/offscreen).
        from .offscreen import install as install_offscreen
        install_offscreen(engine)
        # Michael 2026-11-10 condition 2: the truth gate's canon comes from the APPROVED request, not the spec summary.
        from .product_review import install_review_request
        install_review_request(engine, prompt)
        # The owner's account only (OMNI_SKILL_CHECKS, off by default): the skills that were prompt text get a real check of the product.
        from .skill_checks import install as install_skill_checks
        install_skill_checks(engine, request.get('user_id'))
        # 2026-11-17: the generator is told the facts the review checks, before it writes (fact_canon.install_facts)
        from .fact_canon import install_facts
        install_facts(engine, prompt)
        # conversation agent phase 3: the customer's own page structure, in order, reaches the generator
        from .page_outline import install as install_page_outline
        install_page_outline(engine, prompt)
        _install_quarantine_history(jobs, build_id)
        model_budget_binding = bind_model_budget_to_reservation(gateway, request)
        model_budget_binding = bind_build_difficulty(gateway, model_budget_binding, attempt_pool, build_id)
        agentic_repair = _install_agentic_repair(engine, request)
        # Directive 2026-10-09 §10/§12: stop between steps; live log.
        control = build_control_for(jobs, build_id, model_budget_binding)
        install_build_control(engine, gateway, control)
        if attempt_pool is not None:
            control.flush = lambda: _persist_build_attempts(attempt_pool, jobs, build_id, gateway, required=True)
            if hasattr(gateway, 'on_attempt_start'):
                gateway.on_attempt_start = control.flush_attempts   # write-ahead ledger
            # A recovered build: calls a lost worker already made are still owed.
            gateway.prior_metered = prior_worker_metered_cost(attempt_pool, build_id)
        loaded = carried_budget = source_build = None
        new_rounds = False      # another build's finished loop that failed, continued by this approved one (never a recovery of its own): the rounds are counted from 0
        pictures_of = build_id if claim is None else claim.get('picture_build_id') or build_id
        if claim is not None:
            # S4.2: the janitor requeued this build to continue. Its checkpoint is read back and every byte checked
            # HERE -- after the earlier workers' cost is known to the settlement (prior_metered), before any paid call of
            # this run -- so a checkpoint that cannot be trusted fails the build before anything is spent again.
            recorded = build_checkpoint.resume_record(claim)
            if recorded is not None:
                loaded = build_checkpoint.load(recorded, store=getattr(workspace, 'storage', None),
                                               unzip=getattr(workspace, '_unzip_repo', None),
                                               build_id=claim.get('checkpoint_build_id') or build_id,
                                               contract_fingerprint=request.get('build_contract_fingerprint'))
                # what its checks said is believed only by the code that ran them; a deploy in between verifies the version again
                same_code = build_checkpoint.same_code(recorded)
                # the loop had ended on a version that passed: only the gates and the commit are left, also after the build's stop time (the
                # janitor needs 15 minutes to find a lost worker). A model call or a round of checks puts the stop time back (BuildControl.new_work)
                control.delivering = bool(same_code and recorded['stage'] == 'finished' and recorded.get('report_passed'))
                # the installs below then read the pictures the build has and pay for no new one (site_art, image_retry): the provider's requests do not pass
                # through before_model_call. A build that continues ANOTHER build reads them under that build's id (picture_build); a new
                # picture would change the prompt its checkpoint was written from, and be paid for a build that then stops (check_prompt)
                source_build = claim.get('checkpoint_build_id')      # the owner continues another build: a new build id
                new_rounds = bool(source_build and recorded['stage'] == 'finished' and not recorded.get('report_passed'))
                if control.delivering or (source_build and recorded['stage'] != 'spec'):
                    getattr(engine, 'core', engine).only_delivering = True
                if capability_stage is not None and (control.delivering or source_build):
                    capability_stage.only_delivering = True
                # the same budgets: what the earlier workers recorded (their metered cost and the authorized amount of
                # their unanswered call, which the settlement adds) comes off the build's reserved budget and call limit,
                # read in ONE snapshot that also becomes the settlement's prior_metered (re-review of 73ed4b7, S1)
                if not (claim.get('recovery') or {}).get('manual') or claim['epoch']:      # a continued build whose own worker was lost: that worker's spend counts
                    carried_budget = build_checkpoint.resume_budget(
                        gateway, attempt_pool, build_id, worker=getattr(getattr(gateway, 'recorder', None), 'trace_id', None))
        def start_agent_recorder() -> None:
            control.recorder = agent_recorder
            # S4.2: a build that continues carries the lost worker's finished tasks into its run, never re-runs them
            agent_recorder.start(from_brief='Approved project brief' in (prompt or ''),
                                 **({'resume': {'checkpoint': build_checkpoint.label(recorded), 'stage': recorded['stage'],
                                                'round': 0 if new_rounds else recorded.get('round'), 'written_at': recorded.get('written_at'),
                                                'report_passed': recorded.get('report_passed'), 'verify_again': not same_code,
                                                'repository': loaded.resume.repository if loaded is not None else None,
                                                'repository_sha256': (recorded.get('snapshot') or {}).get('sha256')}}
                                    if recorded is not None else {}))
        if loaded is not None and getattr(agent_recorder, 'enforce', False):
            agent_recorder.continue_from(loaded.resume.spec)
        plan_drives = bool(getattr(agent_recorder, 'enforce', False))
        if plan_drives:
            # OMNI_PLAN_DRIVEN=owner: a plan that cannot run ends the build here, before the pictures -- the first paid step
            agent_recorder.reservation = model_budget_binding
            agent_recorder.prepare(engine)
            start_agent_recorder()
        if capability_stage is not None:
            # a free game (game_engine_for's own test) makes its pictures itself: no generic hero or icon is made for it, said not silent
            from .generated_images import without_free_game_pictures
            capability_plan = without_free_game_pictures(capability_plan, request=request, prompt=prompt)
            # the owner's content-route build: site_art draws a picture for each service and dish, so the planner's per-item pictures are not paid twice
            from .generated_images import without_site_art_item_pictures
            capability_plan = without_site_art_item_pictures(capability_plan, engine=engine, request=request, prompt=prompt)
            _report_phase(jobs, build_id, 'ASSETS', 'generating and verifying required assets')
            # #324 (Michael 2026-11-13): an image is generated from an ENGLISH prompt translated once from the brief
            # (saved, never translated again) with a fixed negative list. The translation is a call through THIS
            # gateway -- after its budget and write-ahead ledger are bound -- so it is metered like any other call.
            from .image_prompt import gateway_translator, prepare_image_prompts
            artifact_store = getattr(getattr(capability_stage, 'executor', None), 'artifact_store', None)
            resolver = getattr(capability_stage, 'assignments_resolver', None)
            capability_plan = prepare_image_prompts(
                capability_plan, translate=gateway_translator(gateway), store=artifact_store,
                build_id=pictures_of, project_id=internal_project_id,      # the line the first build was drawn from, not a new translation
                only=set((resolver(capability_plan) if resolver else {}) or {}))
            capability_evidence = capability_stage.prepare(
                build_id=build_id, project_id=internal_project_id, plan=capability_plan,
                authorized_maximum_usd=capability_ceiling_for(request),   # the founder: the safety bound
                now=time.time(),
                **({'continues': source_build} if source_build else {}),      # the pictures that build paid for are taken over, not bought again
            )
        stage_timer.mark('PREPARING')
        if agent_recorder is not None:  # Agent OS: the real build as a durable agent task graph
            if not plan_drives:
                start_agent_recorder()
            if hasattr(agent_recorder, 'bind'):     # plan-governed builds: plan limits + per-task charging
                # the chain itself is wrapped after the last gate is installed (guard, below)
                agent_recorder.bind(engine, gateway, guard=False)
            if getattr(agent_recorder, 'enforce', False):   # ...and the approved criteria are the test basis (G3)
                install_approved_criteria(engine, {'acceptance_criteria': getattr(agent_recorder, 'acceptance_criteria', None)})
        round_snapshots: list[dict] = []
        # Keep original best-effort snapshots until independently proven in
        # the real R2/Oracle environment; strict mode is opt-in and fail-closed.
        engine.require_durable_snapshots = os.getenv('OMNI_STRICT_ROUND_EVIDENCE') == '1'
        if engine.require_durable_snapshots and not (
                callable(getattr(getattr(workspace, 'storage', None), 'put_bytes', None)) and
                callable(getattr(workspace, '_zip_repo', None))):
            raise RuntimeError('strict durable round evidence backend unavailable')
        install_round_snapshots(engine, workspace, build_id, round_snapshots, control)
        install_visual_sink(engine, workspace, build_id)
        from .design_review import install_design_critic
        design_review_on = install_design_critic(engine, request, prompt)
        from .brief_judge import attach as attach_brief_judge      # OMNI_BRIEF_JUDGE=owner: report only; nothing with the flag off
        attach_brief_judge(engine, request, prompt, build_id=build_id)
        install_rejected_json_sink(gateway, workspace, build_id)
        set_acceptance_scope(engine, build_contract.to_dict() if build_contract is not None else None)
        from .behavior_acceptance import bind_account
        bind_account(getattr(engine, 'executor', None), request.get('user_id'))
        control.checkpoint()
        # #324 (Michael 2026-11-13): the plan's verified generated images go INTO the page -- with their purpose,
        # dimensions and an alt from the brief -- and the build is not accepted until each is visible with that alt.
        build_prompt = prompt
        if capability_stage is not None and capability_evidence is not None:
            from .generated_images import install as install_generated_images
            build_prompt = install_generated_images(
                engine, prompt=prompt, plan=capability_plan, evidence=capability_evidence,
                store=getattr(getattr(capability_stage, 'executor', None), 'artifact_store', None),
                # lens 11 / I-01, before code. The questions are recorded for the checkpoint; a continued build
                # replays a verdict only for the same image bytes and asks the model again for any other (S4)
                vision=(None if not image_match_enabled(request) else build_checkpoint.vision_for(
                    engine, gateway, recorded)),
                # the owner, 2026-11-30: a picture the customer asked for that does not match is made once more (one extra
                # image per slot, from the capability ceiling, through this stage's executor and cost ledger)
                retrier=_image_retrier(capability_stage, capability_plan, build_id=build_id,
                                       project_id=internal_project_id, request=request, prompt=prompt))
            image_match = getattr(getattr(engine, 'core', engine), 'image_match', None)
            if image_match is None and getattr(getattr(engine, 'core', engine), 'generated_images', None):
                # not run by rollout: said in the evidence and the log, never a silent pass
                logging.getLogger(__name__).warning('IMAGE_MATCH_NOT_RUN build=%s %s', build_id, IMAGE_ROLLOUT_NOT_RUN)
                image_match = [{'status': 'NOT_RUN', 'reason': IMAGE_ROLLOUT_NOT_RUN}]
                setattr(getattr(engine, 'core', engine), 'image_match', image_match)
            # 2026-12-02: an image the provider left out (rate limited through every retry) is said like a dropped one
            from .generated_images import rate_limited_rows
            limited_rows = rate_limited_rows(capability_plan, capability_evidence)
            if limited_rows:
                image_match = list(image_match or []) + limited_rows
                setattr(getattr(engine, 'core', engine), 'image_match', image_match)
            if image_match:
                capability_evidence = {**capability_evidence, 'image_match': image_match}
            image_retry = getattr(getattr(engine, 'core', engine), 'image_retry', None)
            if image_retry:
                capability_evidence = {**capability_evidence, 'image_retry': image_retry}
        # The owner, 2026-11-30 (bld_0e1609ea): a small badge or UI icon the customer asked for ("אייקון טבעוני") is an
        # inline SVG with its label, and the app-style icon ("אייקון", "אייקון לאתר") is the logo kit's, never a generated
        # picture (badge_icons)
        from .badge_icons import install as install_badge_icons
        build_prompt, badge_rows, icon_row, platform_rows = install_badge_icons(build_prompt, source=prompt)
        if badge_rows:
            setattr(getattr(engine, 'core', engine), 'badge_icons', badge_rows)
            # the badges bound to items ("טבעוני ללימון-נענע ולתות"): the finished page is compared to that table, and a
            # wrong badge (a wrong dietary claim) fails the build (the owner, 2026-11-30)
            from .badge_icons import badge_table, install_acceptance
            badge_bindings = badge_table(prompt)
            if install_acceptance(engine, badge_bindings) and capability_evidence is not None:
                capability_evidence = {**capability_evidence, 'badge_table': {
                    'rows': badge_bindings['rows'], 'complete': badge_bindings['complete']}}
        if icon_row:
            setattr(getattr(engine, 'core', engine), 'icon_from_logo', icon_row)
        if platform_rows:
            setattr(getattr(engine, 'core', engine), 'platform_icons', platform_rows)
            # the glyph is placed by the platform and the link is checked in the page, with no model in either
            from .platform_icons import install as install_platform_icons
            install_platform_icons(engine, platform_rows)
        if capability_evidence is not None:
            capability_evidence = {**capability_evidence, **({'badge_icons': badge_rows} if badge_rows else {}),
                                   **({'icon_from_logo': icon_row} if icon_row else {}),
                                   **({'platform_icons': platform_rows} if platform_rows else {})}
        # 2026-11-15 ("סבא שמעון"): the customer's own photo, chosen as the main image as is, goes in unchanged
        getattr(engine, 'core', engine).site_art_own_build_id = build_id
        getattr(engine, 'core', engine).site_art_build_id = pictures_of   # site_art (inside BuildGates.install) keys its pictures by the build
        build_prompt = BuildGates.install(engine, build_prompt=build_prompt, prompt=prompt, request=request,
                                          attempt_pool=attempt_pool, workspace=workspace, gateway=gateway)
        _report_phase(jobs, build_id, 'GENERATING', 'generating code, building, testing and repairing')
        from .fact_canon import needs_customer_input
        getattr(engine, 'core', engine).missing_input = (                    # #335 (d)
            lambda messages: needs_customer_input(messages, build_prompt))
        install_build_rescue(engine, request)
        if getattr(agent_recorder, 'enforce', False):
            agent_recorder.guard(engine)           # outside every gate: the plan's verdict is the whole chain's
        install_repair_strategy(engine, request)    # V10 task 1: the owner's account by default (OMNI_REPAIR_STRATEGY)
        from . import codegen_tools                 # OMNI_CODEGEN_TOOLS, off by default: the writer runs its product before the gates
        codegen_tools.install(engine, request=request, gateway=gateway, control=control, prompt=build_prompt,
                              earlier=build_checkpoint.codegen_tools_of(claim),
                              security_scan=security_fn)
        # S4.2: every checkpoint of this run goes to object storage and to build_jobs.evidence_json (CheckpointWriter);
        # a build the janitor requeued to continue reads its last checkpoint back, every byte checked, and goes on
        resume = None
        store, zip_repo = getattr(workspace, 'storage', None), getattr(workspace, '_zip_repo', None)
        if claim is not None and callable(getattr(store, 'put_bytes', None)) and callable(zip_repo):
            checkpoints = build_checkpoint.CheckpointWriter(
                pool=attempt_pool, build_id=build_id, epoch=claim['epoch'], store=store, zip_repo=zip_repo,
                contract_fingerprint=request.get('build_contract_fingerprint'), prompt=build_prompt, engine=engine,
                round_snapshots=round_snapshots, flush=control.flush,
                worker=getattr(getattr(gateway, 'recorder', None), 'trace_id', None),
                why_not=build_checkpoint.not_resumable_reason(engine), picture_build_id=pictures_of)
            getattr(engine, 'core', engine).checkpoint_hook = checkpoints
        if loaded is not None:
            # loaded and checked before any paid call (above); the prompt is final only now
            build_checkpoint.check_prompt(recorded, build_prompt)
            from .photo_consent import check_continued
            check_continued(engine, loaded.resume)          # a saved version with a photo its owner has since refused is not delivered
            not_restored = build_checkpoint.restore_executors(engine, loaded.executors)
            if not new_rounds:
                round_snapshots[:0] = loaded.round_snapshots      # the source build keeps its own list
            evidence_restored = build_checkpoint.restore_round_evidence(engine, loaded.round_evidence if same_code else {})
            recovery_evidence = {**(recovery_evidence or {}), 'resumed_from': loaded.resumed_from(
                carried_budget=carried_budget, history_not_restored=not_restored)}
            recovery_evidence['resumed_from']['check_evidence_restored'] = evidence_restored      # the stored versions whose checks need no second run
            resume = loaded.resume
            recovery_evidence['resumed_from']['stored_checks_believed'] = same_code
            # the code builder's crew (site_content/crew_stage.py): the brief the stored spec carries is applied again and
            # the gate re-locked to its contract; the art director is asked nothing
            site_content.resume_crew(engine, resume.spec, prompt=prompt)
            from .game_kit.builder import resume_request
            resume_request(engine, build_prompt)      # a game's checks read the customer's words, which only the architect keeps
            logging.getLogger(__name__).info('BUILD_RESUMED build=%s from %s', build_id, build_checkpoint.label(recorded))
            if not same_code:
                resume = dataclasses.replace(resume, verify_again=True)
            if new_rounds:
                resume = dataclasses.replace(resume, fresh_rounds=True)
            if resume.draft:
                codegen_tools.interrupted(engine, resume.repository)
        from .build_stages import time_checks
        time_checks(engine, stage_timer)                # after the last gate: CHECKING and REPAIRING apart from GENERATING
        if resume is not None:
            result = engine.build(build_prompt, resume=resume)
        else:
            result = engine.build(build_prompt)
        stage_timer.mark('REVIEWING')
        # the code builder's crew (site_content/crew_review.py, OMNI_SITE_CREW_CODE_REVIEW): its reviewer looks at the
        # product that passed every gate; a revision replaces the result only when it passes every gate again
        resumed_stage = None if resume is None else ('round' if resume.fresh_rounds else resume.stage)
        result = site_content.review_crew(engine, result, resumed_stage=resumed_stage)
        if meaning is not None:           # a borrowed name in text people read goes to the developer once; a version that passed is never lost to it
            result = meaning.give_back(engine, result, gateway=gateway, resumed_stage=resumed_stage, recovered=bool((claim or {}).get('epoch')))
        # the size of a free game's hero on a phone goes back once (game_free/size_return.py, OMNI_GAME_PHONE_PLAY); the same object back when it is not installed
        from .game_free.size_return import evidence as size_return_evidence, run as run_size_return
        result = run_size_return(engine, result, resumed_stage=resumed_stage, recovered=bool(claim) and bool(claim.get('epoch')))
        # the free game's picture reviewer (game_free/picture_returns.py, OMNI_GAME_PLAYTEST_RETURNS): the same object back when it is not installed
        from .game_free.picture_returns import evidence as picture_returns_evidence, run as run_picture_returns
        result = run_picture_returns(engine, result, resumed_stage=resumed_stage,
                                     recovered=bool((claim or {}).get('epoch')))
        # the free game's action buttons (game_free/buttons.py, OMNI_GAME_BUTTONS): one return for a fault the play found, then the customer's line. The same object back when it is off
        from .game_free.buttons import evidence as buttons_evidence, run as run_buttons_return, say as say_buttons
        result = run_buttons_return(engine, result, resumed_stage=resumed_stage, recovered=bool((claim or {}).get('epoch')))
        # what of the request is seen, and the controls that do not work (brief_judge.py, OMNI_BRIEF_JUDGE): report only, the same result back
        from .brief_judge import run as run_brief_judge, settle as settle_brief_judge
        result = run_brief_judge(engine, result, resumed_stage=resumed_stage, recovered=bool(claim and claim.get('epoch')))
        # a continued build that only delivers a finished game takes the clips the first build paid for and never received (game_free/collect_videos.py)
        from .game_free.collect_videos import evidence as paid_videos_evidence, run as collect_paid_videos
        result = collect_paid_videos(engine, result, resumed_stage=resumed_stage, continues=bool(source_build), recovered=bool(claim and claim['epoch']))
        say_buttons(engine, result)          # last: a check of the collected clips writes the behaviour row anew
        settle_brief_judge(engine)          # the two reports are read on one screen: they do not contradict each other
        if meaning is not None:
            meaning.finish(result)              # the last look, at the version that is delivered
        if agent_recorder is not None and hasattr(agent_recorder, 'raise_if_violated'):
            agent_recorder.raise_if_violated()   # plan-governed: a swallowed violation still fails closed
        _report_phase(jobs, build_id, 'VERIFYING', 'running quality, security and rights gates')
        quality = quality_fn(spec=result.spec, repository=result.repository, minimum_score=min_quality)
        security = security_fn(result.repository)

        core_ready, error_code, error_message = evaluate_release_gates(
            result=result, quality=quality, security=security, rights=rights)
        # Release policy (directive 2026-10-10): a check that did not run is not
        # a pass; mandatory checks must PASS for this exact repository.
        quality_report = release_quality_report(build_id, engine, gateway, result, quality, security, rights)
        persist_quality_report(attempt_pool, quality_report, request.get('internal_project_id'))
        if core_ready:
            from .release_policy import enforcement_mode, explain
            if enforcement_mode() == 'enforce':
                if quality_report is None:
                    core_ready, error_code, error_message = (
                        False, 'release_policy_unavailable',
                        'release policy: required quality report could not be generated')
                elif quality_report.blocking:
                    core_ready, error_code, error_message = False, 'release_policy_failed', explain(quality_report)
        if capability_stage is not None:
            capability_evidence = capability_stage.finalize_native(
                build_id=build_id, plan=capability_plan, core_ready=core_ready,
                evidence={'verification': bool(result.report.passed and result.status == 'ready'),
                          'quality': bool(quality.passed), 'security': bool(security.passed),
                          'rights': bool(rights.publish_allowed)},
            )
            verdicts = getattr(getattr(engine, 'core', engine), 'image_match', None)
            if verdicts:                                   # lens 11: the image check stays in the build's evidence
                capability_evidence = {**capability_evidence, 'image_match': verdicts}
            image_retry = getattr(getattr(engine, 'core', engine), 'image_retry', None)
            if image_retry:                                # ...and so does each image's one retry
                capability_evidence = {**capability_evidence, 'image_retry': image_retry}
            badge_rows = getattr(getattr(engine, 'core', engine), 'badge_icons', None)
            if badge_rows:                                 # the badges drawn as SVG stay in the build's evidence
                capability_evidence = {**capability_evidence, 'badge_icons': badge_rows}
                kept_table = getattr(getattr(engine, 'core', engine), 'badge_table', None)
                if kept_table:                             # the badge table and whether the page was compared to it
                    table_check = getattr(getattr(engine, 'core', engine), 'badge_checker', None)
                    last = getattr(table_check, 'last', None)
                    capability_evidence = {**capability_evidence, 'badge_table': {
                        'rows': kept_table['rows'], 'complete': kept_table['complete'],
                        'compared_to_the_page': last is not None, 'not_checked': (last or {}).get('not_checked', [])}}
            site_art_report = getattr(getattr(engine, 'core', engine), 'site_art', None)
            if site_art_report is not None:                # the owner's site pictures: what was made, each fallback and its reason
                capability_evidence = {**capability_evidence, 'site_art': site_art_report}
            again_row = _asked_again_evidence(attempt_pool, build_id)
            if again_row:                                  # a continued build that sent a request of unknown outcome once more
                capability_evidence = {**(capability_evidence or {}), **again_row}
            icon_row = getattr(getattr(engine, 'core', engine), 'icon_from_logo', None)
            if icon_row:                                   # and so does where the app-style icon comes from
                capability_evidence = {**capability_evidence, 'icon_from_logo': icon_row}
            platform_rows = getattr(getattr(engine, 'core', engine), 'platform_icons', None)
            if platform_rows:                              # and the platform icons (ready-made, never generated)
                capability_evidence = {**capability_evidence, 'platform_icons': platform_rows}
                core_now = getattr(engine, 'core', engine)     # ...with what the page check found and the platform placed
                capability_evidence = {**capability_evidence,
                                       'platform_icon_links': list(getattr(core_now, 'platform_icon_links', None) or []),
                                       'platform_icon_placed': list(getattr(core_now, 'platform_icon_placed', None) or [])[:40]}
        capability_ready = True if capability_stage is None else bool(capability_evidence.get('required_ready'))
        ready = core_ready and capability_ready
        gate_waste = _gate_waste(engine, None, result.repair_rounds)
        if core_ready and not capability_ready:
            error_code, error_message = 'capability_gate_failed', 'required capability evidence is not VERIFIED'
        if not core_ready and getattr(result, 'stop_reason', '') == 'needs_customer_input':
            # #335 (d): the customer is asked (the chat shows this code), not more repair rounds
            error_code = 'needs_customer_input'
            error_message = 'missing from the customer: ' + ', '.join(
                getattr(getattr(engine, 'core', engine), 'needs_input', None) or ())

        stage_timer.mark('SAVING')
        repo = dict(result.repository)
        repo.update(platform.brain.creative.repository_files(
            brain.creative, capability_evidence=capability_evidence
        ))
        repo.update(platform.rights.repository_files(rights, original_prompt=prompt))
        plan = subscriptions.plan_for(request['user_id'])
        repo = platform.branding.decorate_repository(
            repo, plan=plan.code,
            # Rows written before migration 015 have no public id; the
            # internal tenant key is an opaque hash, so falling back to it
            # leaks nothing, it is just less friendly in provenance.json.
            project_id=request.get('public_project_id') or internal_project_id,
            requested_visible=request.get('branding_visible'),
            white_label_name=request.get('white_label_name'),
        )
        # Golden E2E #1 (2026-10-07): the first READY build could not be
        # modified ("predates spec tracking (M4B)") because the live build
        # never stored its ProductSpec. The version and its spec are written
        # in one transaction, the same pattern modification acceptance uses.
        # Golden E2E #1 (2026-10-07): a build that failed verification or
        # quality was still committed as the project's newest version, so the
        # next modification ran against the failed product. Only a build whose
        # code passed (READY, or blocked solely by rights evidence, which the
        # rights gate documents as committed-but-not-releasable) becomes a
        # version.
        commit_version = ready or error_code == 'rights_gate_not_clear'
        # CEO 2026-11-08 (bld_ca727ba7: a failed founder build left nothing to open): for the founder account only, the
        # best repaired candidate of a build that failed verification/quality is still committed as a DRAFT version,
        # so it can be opened in Preview next to the list of failed checks. The build stays FAILED and nothing is
        # released or billed as ready; customers are unchanged (Golden E2E #1 rule). OMNI_FOUNDER_DRAFT_VERSIONS=0 off.
        founder_draft = (not commit_version and _founder_draft_allowed(request, error_code)
                         and bool(getattr(result, 'repository', None)))
        commit_version = commit_version or founder_draft
        pool = getattr(workspace, 'pool', None)
        if not commit_version:
            version = None
        elif spec_repo is not None and pool is not None:
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        version = workspace.commit(project_id=internal_project_id, repository=repo,
                                                   message=_version_message(build_id, founder_draft, gate_waste.get('banner')), cur=cur)
                        spec_repo.save(version_id=version.id, project_id=internal_project_id,
                                       spec=result.spec, cur=cur)
        else:
            version = workspace.commit(project_id=internal_project_id, repository=repo,
                                       message=_version_message(build_id, founder_draft, gate_waste.get('banner')))
        version_id = version.id if version is not None else None
        artifact_key = getattr(version, 'artifact_key', None) if version is not None else None
        if ready and version is not None:
            # visual_qa.motion (S-1): only on a version that is saved -- after the quality, security, rights and release
            # gates passed and the version was committed, before the evidence is written. A build whose gate failed gets none.
            from .visual_qa import motion_after_saved_version
            motion_after_saved_version(getattr(engine, 'executor', None), getattr(result, 'repository', None),
                                       bool(getattr(getattr(result, 'report', None), 'passed', False)))
        else:
            from .visual_qa import motion_not_saved
            motion_not_saved(getattr(engine, 'executor', None),
                             f"{error_code or 'no error code'}" if not ready else 'no version was committed')

        spent, calls = spend_snapshot(gateway)
        from .verification_group import kept_failures
        evidence = {
            'gates': {
                # failures: every failure of the kept version, lowest stage first -- what the customer's announcement
                # reads (build_announcement); reported: the report as the repair loop saw it, its summary line kept.
                'verification': {'passed': bool(result.report.passed and result.status == 'ready'),
                                 'failures': [{'acceptance_id': f.acceptance_id, 'message': f.message,
                                               'evidence': f.evidence} for f in kept_failures(result)],
                                 'reported': [{'acceptance_id': f.acceptance_id, 'message': f.message}
                                              for f in result.report.failures]},
                'quality': quality.to_dict(),
                'security': security.to_dict(),
                'rights': rights.to_dict(),
            },
            'release_ready': bool(ready) and not gate_waste['critical_quarantine'],
            'founder_draft_version': bool(founder_draft),
            'build_contract': contract_evidence,
            'capabilities': capability_evidence,
            'infrastructure': infrastructure_evidence,
            'repair_rounds': result.repair_rounds,
            'repair_stop_reason': getattr(result, 'stop_reason', None) or None,
            # the repair loop's own trace (autonomous_core): what each round failed on, changed, and what a guard
            # refused -- before this only the agentic repairer's steps were kept, so "changed: []" was all one could see
            'repair_trace': [dict(t) for t in (getattr(getattr(engine, 'core', engine), 'trace', None) or [])][-40:],
            # DECISIONS 8: every edit the repairer made to a builder's test, and every one it was refused
            'test_edits': (lambda g: g.evidence() if g is not None else None)(
                getattr(getattr(engine, 'core', engine), 'test_edits', None)),
            **taxonomy_evidence(engine, ready=bool(ready and result.report.passed and result.status == 'ready')),
            'build_log_tail': result.report.build_log[-4000:],
            'model_route_events': [e.__dict__ for e in getattr(gateway, 'events', [])], **rejected_json_evidence(gateway),
            'provider_usage': provider_usage_evidence(gateway),
            'provider_spend_usd': str(build_spend(gateway, spent)), 'external_model_calls': calls,
            'provider_spend_basis': SPEND_BASIS,
            'model_budget_binding': model_budget_binding, **memory_evidence,
            'design_review': {'enabled': bool(design_review_on), 'reviews': _design_reviews(engine)},
            'agentic_repair': {'enabled': bool(agentic_repair),
                               'trace': list(getattr(getattr(engine, 'repairer', None), 'trace', []) or [])[-60:]},
            'llm_cap_overage': llm_cap_overage(request, spent),
            'asset_capabilities': asset_capability_status(capability_plan),
            # Agent OS §11: which skills shaped the build and what QA review found.
            # Law 4 (owner 2026-12-12): `skills_applied` lists only skills a review round actually executed; the rest
            # are in `skills_not_executed` with why (guidance only / not run), and `skills_effect` has each status.
            **_skills_evidence(list(getattr(getattr(engine, 'executor', None), 'reviews', None) or [])),
            # Dynamic skill orchestration: which skills each prompt-writing agent was given for this build's product kind, and why
            # any was left out. kind 'unknown' (fallback true) means every skill was loaded as before.
            'skill_loading': _skill_loading_evidence(engine),
            'product_review': list(getattr(getattr(engine, 'executor', None), 'reviews', None) or []),
            # Michael 2026-11-10: gates that judged the wrong artefact, and what they cost -- a separate line, never
            # hidden inside the build's cost.
            'gate_waste': gate_waste,
            # Directive 2026-10-09 §17: real-browser flow check ('unavailable' is never read as passed).
            'browser_check': getattr(getattr(engine, 'executor', None), 'last_probe', None),
            # Autonomous completion §1: behavioural acceptance inside the build (last run + every round).
            'behavior_acceptance': behavior_evidence(engine),
            'consistency_gate': consistency_evidence(engine),
            'preview_smoke': preview_smoke_evidence(engine),
            'visual_qa': visual_evidence(engine),
            **size_return_evidence(engine),                # 'game_size_return', only on a build with phone play
            **picture_returns_evidence(engine),            # 'game_picture_returns', only on a build that has the stage
            **buttons_evidence(engine),                    # 'game_buttons', only with OMNI_GAME_BUTTONS
            **paid_videos_evidence(engine),                # 'game_paid_videos', only on a continued build that delivers a finished game with video
            'site_route': site_content.report(engine),     # the content route: decided, why, and what it did
            'request_cut': _request_cut_evidence(prompt),  # the owner, 2026-11-26: a cut of the request, never silent
            'quality_report': quality_report.to_dict() if quality_report is not None else None,
            'round_snapshots': round_snapshots,
            'kept_round': kept_round(engine, result),     # the round whose evidence the stage rows read
            **plan_evidence(agent_recorder),              # OMNI_PLAN_DRIVEN=owner: per task, who ran, what it made, what checked it
            **_selftest_pictures_evidence(request),       # a self-test build asked for no site or game art: said here
            # offscreen.rewrite: every hiding rule the platform rewrote in the generated code ('path:line prop value')
            'offscreen_rewrites': list(getattr(getattr(engine, 'core', engine), 'offscreen_rewrites', None) or [])[:40],
        }
    except BuildCancelled as exc:
        spent, calls = spend_snapshot(gateway)
        economics_quote = request.get('economics_quote') or {}
        if economics_quote:
            billing, settlement_evidence, actual_cost = resolve_m5_billing(
                subscriptions, build_id=build_id, ready=False, gateway=gateway,
                capability_evidence=capability_evidence, economics_quote=economics_quote,
            )
        else:
            billing = resolve_billing(subscriptions, build_id=build_id, ready=False, spent=spent, external_calls=calls)
            settlement_evidence, actual_cost = {'action': billing}, spent if billing == 'settled' else None
        from .build_control import GateEscalation
        escalated = isinstance(exc, GateEscalation)
        jobs.transition(
            build_id=build_id, expected=BuildStatus.RUNNING, target=BuildStatus.CANCELLED,
            error_code='gate_escalation' if escalated else 'cancelled_by_user', error_message=str(exc)[:500],
            evidence_json={'billing': billing, 'economics_quote': economics_quote or None,
                           **({'gate_waste': _gate_waste(engine, None, 0), 'escalation': str(exc)[:500]}
                              if escalated else {}),
                           'economics_settlement': settlement_evidence, 'build_contract': contract_evidence,
                           'cost_data_missing': _evidence_gaps(settlement_evidence, gateway, capability_evidence, economics_quote),
                           'provider_usage': provider_usage_evidence(gateway), **taxonomy_evidence(engine),
                           **_aborted_review_evidence(engine),
                           'model_route_events': [e.__dict__ for e in getattr(gateway, 'events', [])], **rejected_json_evidence(gateway),
                           'provider_spend_usd': str(build_spend(gateway, spent)), 'external_model_calls': calls,
                           'provider_spend_basis': SPEND_BASIS, 'model_budget_binding': model_budget_binding,
                           **memory_evidence, **_asked_again_evidence(attempt_pool, build_id)},
            actual_provider_cost_usd=actual_cost,
            ai_cost_usd=recorded_ai_cost(settlement_evidence),   # the owner 2026-11-26: recorded at the source
        )
        return BuildStatus.CANCELLED.value
    except InfrastructureStageBlocked as exc:
        spent, calls = spend_snapshot(gateway)
        economics_quote = request.get('economics_quote') or {}
        if economics_quote:
            billing, settlement_evidence, actual_cost = resolve_m5_billing(
                subscriptions, build_id=build_id, ready=False, gateway=gateway,
                capability_evidence=capability_evidence, economics_quote=economics_quote,
            )
        else:
            billing = resolve_billing(subscriptions, build_id=build_id, ready=False, spent=spent, external_calls=calls)
            settlement_evidence, actual_cost = {'action': billing}, spent if billing == 'settled' else None
        jobs.transition(
            build_id=build_id, expected=BuildStatus.RUNNING, target=BuildStatus.FAILED,
            error_code='infrastructure_not_configured', error_message=str(exc)[:2000],
            result_version_id=version_id, artifact_key=artifact_key,
            evidence_json={'billing': billing, 'economics_quote': economics_quote or None,
                           'economics_settlement': settlement_evidence, 'build_contract': contract_evidence,
                           'cost_data_missing': _evidence_gaps(settlement_evidence, gateway, capability_evidence, economics_quote),
                           'infrastructure': exc.evidence,
                           'provider_usage': provider_usage_evidence(gateway), **taxonomy_evidence(engine),
                           **_aborted_review_evidence(engine),
                           'model_route_events': [e.__dict__ for e in getattr(gateway, 'events', [])], **rejected_json_evidence(gateway),
                           'provider_spend_usd': str(build_spend(gateway, spent)), 'external_model_calls': calls,
                           'provider_spend_basis': SPEND_BASIS, **memory_evidence, **_asked_again_evidence(attempt_pool, build_id)},
            actual_provider_cost_usd=actual_cost,
            ai_cost_usd=recorded_ai_cost(settlement_evidence),   # the owner 2026-11-26: recorded at the source
        )
        raise
    except CapabilityStageBlocked as exc:
        spent, calls = spend_snapshot(gateway)
        economics_quote = request.get('economics_quote') or {}
        # Lens 11 (2026-11-14): a block raised AFTER the capability stage (the image check) keeps that stage's evidence
        # -- the image was generated and paid for -- and adds its own; a block from the stage itself has only its own.
        blocked_evidence = {**(capability_evidence or {}), **exc.evidence}
        if economics_quote:
            billing, settlement_evidence, actual_cost = resolve_m5_billing(
                subscriptions, build_id=build_id, ready=False, gateway=gateway,
                capability_evidence=blocked_evidence, economics_quote=economics_quote,
            )
        else:
            billing = resolve_billing(subscriptions, build_id=build_id, ready=False, spent=spent, external_calls=calls)
            settlement_evidence, actual_cost = {'action': billing}, spent if billing == 'settled' else None
        jobs.transition(
            build_id=build_id, expected=BuildStatus.RUNNING, target=BuildStatus.FAILED,
            error_code=getattr(exc, 'error_code', 'capability_not_configured'), error_message=str(exc)[:2000],
            result_version_id=version_id, artifact_key=artifact_key,
            evidence_json={'billing': billing, 'economics_quote': economics_quote or None,
                           'economics_settlement': settlement_evidence, 'build_contract': contract_evidence, 'capabilities': blocked_evidence,
                           'cost_data_missing': _evidence_gaps(settlement_evidence, gateway, blocked_evidence, economics_quote),
                           'provider_usage': provider_usage_evidence(gateway), **taxonomy_evidence(engine),
                           **_aborted_review_evidence(engine),
                           'model_route_events': [e.__dict__ for e in getattr(gateway, 'events', [])], **rejected_json_evidence(gateway),
                           'provider_spend_usd': str(build_spend(gateway, spent)), 'external_model_calls': calls,
                           'provider_spend_basis': SPEND_BASIS, **memory_evidence,
                           **_asked_again_evidence(attempt_pool, build_id),
                           **plan_evidence(agent_recorder)},     # a picture gate stopped it: what the plan did until then
            actual_provider_cost_usd=actual_cost,
            ai_cost_usd=recorded_ai_cost(settlement_evidence),   # the owner 2026-11-26: recorded at the source
        )
        raise
    except Exception as exc:
        spent, calls = spend_snapshot(gateway)
        economics_quote = request.get('economics_quote') or {}
        if economics_quote:
            billing, settlement_evidence, actual_cost = resolve_m5_billing(
                subscriptions, build_id=build_id, ready=False, gateway=gateway,
                capability_evidence=capability_evidence, economics_quote=economics_quote,
            )
        else:
            billing = resolve_billing(subscriptions, build_id=build_id, ready=False, spent=spent, external_calls=calls)
            settlement_evidence, actual_cost = {'action': billing}, spent if billing == 'settled' else None
        jobs.transition(
            build_id=build_id, expected=BuildStatus.RUNNING, target=BuildStatus.FAILED,
            error_code=failure_code(exc), error_message=f'{type(exc).__name__}: {exc}'[:2000],
            result_version_id=version_id, artifact_key=artifact_key,
            evidence_json={'billing': billing, 'economics_quote': economics_quote or None,
                           'economics_settlement': settlement_evidence, 'build_contract': contract_evidence,
                           'cost_data_missing': _evidence_gaps(settlement_evidence, gateway, capability_evidence, economics_quote),
                           'provider_usage': provider_usage_evidence(gateway), **taxonomy_evidence(engine),
                           **_aborted_review_evidence(engine),
                           'model_route_events': [e.__dict__ for e in getattr(gateway, 'events', [])], **rejected_json_evidence(gateway),
                           'provider_spend_usd': str(build_spend(gateway, spent)),
                           'external_model_calls': calls, 'provider_spend_basis': SPEND_BASIS,
                           'site_route': _site_route_evidence(engine),
                           **plan_evidence(agent_recorder),
                           'site_art': _site_art_evidence(engine),
                           **_selftest_pictures_evidence(request),
                           'request_cut': _request_cut_evidence(prompt),
                           'model_budget_binding': model_budget_binding, **memory_evidence, **_asked_again_evidence(attempt_pool, build_id)},
            actual_provider_cost_usd=actual_cost,
            ai_cost_usd=recorded_ai_cost(settlement_evidence),   # the owner 2026-11-26: recorded at the source
        )
        raise

    stage_timer.mark('SETTLING')
    economics_quote = request.get('economics_quote') or {}
    if economics_quote:
        billing, settlement_evidence, actual_cost = resolve_m5_billing(
            subscriptions, build_id=build_id, ready=ready, gateway=gateway,
            capability_evidence=capability_evidence, economics_quote=economics_quote,
        )
        evidence['billing'] = billing
        evidence['economics_quote'] = economics_quote
        evidence['economics_settlement'] = settlement_evidence
        evidence['cost_data_missing'] = _evidence_gaps(settlement_evidence, gateway, capability_evidence,
                                                       economics_quote)
    else:
        evidence['billing'] = resolve_billing(subscriptions, build_id=build_id, ready=ready,
                                              spent=spent, external_calls=calls)
        actual_cost = spent if evidence['billing'] == 'settled' else None
        settlement_evidence = None                 # a legacy request: no cost record (recorded_ai_cost -> None)
    from .skill_units.gate import report as skill_gate_report
    evidence['skill_gates'] = skill_gate_report(engine)       # every gate's mode (OFF included) and result
    from .g_apple import report as apple_gate_report
    evidence['g_apple'] = apple_gate_report(engine)           # the design contract and the gate's findings
    from .runtime_load import report as runtime_load_report
    evidence['runtime_load'] = runtime_load_report(engine)    # G8: the measurement of the last check
    from .rtl_verify import report as rtl_verify_report
    evidence['rtl_verify'] = rtl_verify_report(engine)        # warehouse 150: the right-to-left measurement (or NOT_RUN, and why)
    from .app_states import report as app_states_report
    evidence['app_states'] = app_states_report(engine)        # warehouse 130: app or not (and why), the three states
    from .app_design import report as app_design_report
    _app_design = app_design_report(engine)                   # 2026-12-12: only when OMNI_WEBAPP_QUALITY let the build through
    if _app_design is not None:
        evidence['app_design'] = _app_design
    from .business_kit import report as business_kit_report
    _business_kit = business_kit_report(engine)               # E07 stage 3: only when OMNI_BUSINESS_KIT is on
    if _business_kit is not None:
        evidence['business_kit'] = _business_kit
    from .click_flow import report as click_flow_report
    evidence['click_flow'] = click_flow_report(engine)        # warehouse 148: the mode, and each promised action's result
    from .brief_judge import evidence as brief_judge_report
    if meaning is not None:
        evidence.update(meaning.evidence())                   # 'rights_meaning', only on a build with a recorded decision
    evidence.update(brief_judge_report(engine))               # 'brief_judge', only on a build it ran on
    from .a4 import report as asset_plan_report
    evidence['asset_plan'] = asset_plan_report(engine)        # A4: which image is where, and the placement check
    dropped_icons = getattr(getattr(engine, 'core', engine), 'generated_icons_dropped', None)
    if dropped_icons:
        evidence['generated_icons_dropped'] = dropped_icons   # an uploaded logo won over a generated icon (said, not silent)
    strategy = repair_strategy_evidence(engine)
    if strategy is not None:                                  # V10 task 1: when the loop changed target, and why
        evidence['repair_strategy'] = strategy
    rescue = build_rescue_evidence(engine)
    if rescue is not None:                                    # OMNI_BUILD_RESCUE=owner: what the platform fixed itself
        evidence['build_rescue'] = rescue
    from .game_free.kept_answer import evidence as written_anew_evidence
    evidence.update(written_anew_evidence(engine))            # a game whose code broke every try: the customer is told that the next one writes it anew
    from .web_rendition import report as image_weight_report
    evidence['image_weight'] = image_weight_report(engine)    # every image: both digests, bytes, format, size, similarity
    target = BuildStatus.READY if ready else BuildStatus.FAILED
    jobs.transition(
        build_id=build_id, expected=BuildStatus.RUNNING, target=target,
        error_code=error_code, error_message=error_message,
        result_version_id=version_id, artifact_key=artifact_key,
        repair_rounds=result.repair_rounds, evidence_json=evidence,
        actual_provider_cost_usd=actual_cost,
        ai_cost_usd=recorded_ai_cost(settlement_evidence),   # the owner 2026-11-26: recorded at the source
    )
    return target.value


def carries_own_pictures(engine) -> bool:
    """True for a free-form game wired for the customer's pictures (generated art on, game_free.builder): it carries them itself, re-encoded, so the website's
    "every uploaded photo is a visible <img>" step (uploaded_assets.install_main_image) must not run on it. False for every other engine, a free game with the art flag off included."""
    return bool(getattr(engine, 'handles_uploaded_photos', False))


def _review_is_nightly(request) -> bool:
    """True when the picture review must NOT run for this build: the nightly self-test's quote says so, or the quote is missing or
    unreadable (fail closed: a build whose quote cannot be read gets no review; review of #900, S4). The marker is read as strictly
    as the stage plan reads it (stage_routing.quote_nightly_selftest raises on a non-boolean), and a raise here is `True`."""
    from collections.abc import Mapping
    from .stage_routing import quote_nightly_selftest
    try:
        components = ((request or {}).get('economics_quote') or {}).get('components')
        if not isinstance(components, Mapping) or not components:
            return True
        return quote_nightly_selftest(components)
    except Exception:
        return True


# Review of the free nightly run (2026-12-26): the $2 quote of a self-test build prices model calls and the capability planner's pictures, and
# nothing of site or game art, which keep caps of their own (site_art.MAX_BUILD_USD 3.00, game_studio_art.MAX_BUILD_USD 1.50). So a self-test
# build asks for none. It is recognised ONLY by its own marker (stage_routing.request_is_selftest): a request with no quote is ordinary here.
SELFTEST_NO_PICTURES = 'nightly self-test build: its quote does not price site or game art, so none was asked and the build went on without it'


def _selftest_pictures_evidence(request) -> dict:
    """{'pictures_skipped': why} for a self-test build whose site or game would otherwise have had art; {} for every other build."""
    from .stage_routing import request_is_selftest
    try:
        if not request_is_selftest(request):
            return {}
        account = (request or {}).get('user_id')
        from .game_kit.builder import art_mode, is_game_build
        if is_game_build(request):
            from . import game_studio_art
            from .game_free.flag import free_enabled
            from .pricing import owner_account
            if free_enabled(account):
                wanted = game_studio_art.art_enabled(account)
            else:
                wanted = art_mode() == 'provider' or (art_mode() == 'owner' and owner_account(account))
        else:
            from . import site_art
            wanted = site_art.site_art_enabled(account) and site_art.is_site(request.get('prompt') or '')
    except Exception:  # noqa: BLE001 -- evidence never fails a build; a flag that cannot be read raises where the art is decided
        logging.getLogger(__name__).warning('self-test picture evidence failed', exc_info=True)
        return {}
    return {'pictures_skipped': SELFTEST_NO_PICTURES} if wanted else {}


def game_engine_for(jobs, build_id: str, engine, gateway, *, picture_build_id: str | None = None):
    """The builder of the build's output profile (omni_prod/output_profile). A game (`canvas_game_v1`, S12.1) is built by the
    same AutonomousProductEngine with the game agents (omni_prod/game_kit/builder.py); every other build keeps `engine`
    exactly as it was. A game build for an account the output rollout (OMNI_OUTPUT_GAME) does not allow RAISES: the
    conversation refuses such a request first, so reaching the worker means something skipped it, and it is not built.
    `picture_build_id`: the build whose pictures this one continues (build_checkpoint.picture_build); its own id when none."""
    pictures = picture_build_id or build_id
    from .game_kit.builder import art_mode, game_engine, is_game_build
    from .stage_routing import request_is_selftest
    request = jobs.get_request(build_id)
    if not is_game_build(request):
        return engine
    from .feature_flags import output_rollout
    if not output_rollout('game', request.get('user_id')):
        raise PermissionError('this build is a game and the output rollout (OMNI_OUTPUT_GAME) does not allow this account')
    from .game_free.flag import free_enabled
    if free_enabled(request.get('user_id')):
        # OMNI_GAME_FREE=owner and the owner's account: the model WRITES the game against the Studio kit (omni_prod/game_free), no four-kind form
        from .attempt_ledger import RecordingExecutor
        from .game_free.builder import free_game_engine
        from .pricing import owner_account as _owner_account
        from .investor_app import _verification_executor
        from .remote_sandbox import remote_executor_from_env
        recorder = getattr(gateway, 'recorder', None)
        def free_chain(stage):              # the production chain around the free stage, as the four-kind builder's below
            return _verification_executor(None, game_stage=stage)
        photos, art_plan = [], None
        from . import game_studio_art as GA
        from . import game_video as GV
        with_video = GV.video_enabled(request.get('user_id'))         # OMNI_GAME_VIDEO=owner and the owner's account; off (the default): nothing below changes
        # and never for the nightly self-test: it builds a game on that account every night (a missing or unreadable quote counts as nightly)
        with_video = with_video and not _review_is_nightly(request)
        if with_video and not GA.art_enabled(request.get('user_id')):
            raise RuntimeError('OMNI_GAME_VIDEO=owner needs OMNI_GAME_FREE_ART=owner: a clip starts from a drawn picture')
        if GA.art_enabled(request.get('user_id')) and not request_is_selftest(request):   # no art for the self-test: see SELFTEST_NO_PICTURES
            # ALL of the generated-art wiring is here, behind OMNI_GAME_FREE_ART=owner and the owner's account: with the flag off the free builder gets no photos and no
            # plan, the request reaches it unchanged and the website's main-image step runs as before (tests/test_game_free_art.py::TestFlagOffIsMain).
            from . import investor_app
            pool = getattr(investor_app, '_v28_pool', None)
            store = getattr(getattr(getattr(getattr(investor_app, '_v28', None), 'engine', None), 'workspace', None), 'storage', None)
            if request.get('prompt') and GA.strip_bindings(request['prompt']) != request['prompt']:      # the approved request binds the customer's own picture(s)
                photos = GA.photos_from_request(request, pool=pool, store=store)
            # The photo goes to the provider with the owner's own consent recorded (game_studio_art.consent_text); with no provider configured the build stops here.
            # The binding carries the role the customer gave each picture: exactly one marked `person` is the one made into the hero; with none or several, which one
            # shows the person is not known, so none is sent (every picture is carried as g.photo(i), re-encoded) and the report says why.
            photo, note, defaulted = GA.pick_person(photos)
            # The answer on the screen decides (photo_consent, 2026-12-27): no answer or a refusal, and neither the photo nor anything drawn from it is in the game.
            from . import photo_consent
            _pid, _given = str(request.get('public_project_id')), len(photos)
            photos, photo, agreed, why_not = photo_consent.for_build(photos, photo, store=store, project_id=_pid)
            if why_not:
                note, defaulted = why_not, None
            ready = None
            if photo is not None:
                from .game_hero_preview import approved_hero
                import hashlib as _hl
                _sha = _hl.sha256(photo[0]).hexdigest()
                ready = approved_hero(store, project_id=_pid, photo_sha=_sha)   # the hero the owner approved: no second request
            consent = GA.consent_text(request.get('user_id'), video=agreed == photo_consent.VIDEO) if photo else None
            from . import game_look_choice                       # the look the customer approved in the summary (no such line: the look their words ask for), for every picture of this game
            asked = game_look_choice.of_request(request.get('prompt') or '')
            look_notes = [asked.note]
            if ready is not None:
                from .game_hero_preview import other_look_note
                try:
                    look_notes.append(other_look_note(store, project_id=_pid, photo_sha=_sha, look=asked.look))
                except Exception:  # noqa: BLE001 -- only a line of the report: the approved hero itself was read above, and the build goes on with it
                    logging.getLogger(__name__).exception('HERO_LOOK_UNREAD build=%s: the report cannot say in which look the approved hero was drawn', build_id)
                    look_notes.append('the look of the approved hero could not be read')
            from .image_prompt import gateway_translator
            from .providers.image_provider import CappedJournal, PostgresSubmissionJournal, build_image_provider, continued_journal
            from .game_motion_library import Characters
            # the owner's pictures of one game (MAX_IMAGES, 40 since 2026-12-21) are counted per BUILD in the durable journal (the review of #842, S1): the key past the cap of this build's art is refused
            # in the same database transaction that would write it, whichever attempt or worker asks. The hero approved in the preview is one of them.
            rows = continued_journal(PostgresSubmissionJournal(pool), build_id=build_id, picture_build_id=pictures, prefixes=(GA.art_prefix(pictures),))
            journal = CappedJournal(rows, prefix=GA.art_prefix(pictures), cap=GA.MAX_IMAGES - (1 if ready is not None else 0))
            if with_video:         # pictures and video under one cap (game_video.MAX_BUILD_USD), counted in the same durable journal; the picture count stays capped
                journal = GV.budget_journal(journal.inner, build_id=pictures, env=os.environ, picture_cap=journal.cap, pictures_before=1 if ready is not None else 0)
            provider = build_image_provider(os.environ, journal=journal, artifact_store=store)
            if provider is None:
                raise RuntimeError('OMNI_GAME_FREE_ART=owner but no image provider is configured; refusing to fall back to code-drawn art')
            wins = game_look_choice.last_line_of_request(request.get('prompt') or '')          # words of another look that stayed in the request do not decide
            art_plan = GA.ArtPlan(provider=game_look_choice.closing(provider, wins), translate=gateway_translator(gateway, game_look_choice.translator_rule(wins), max_tokens=game_look_choice.GAME_TRANSLATION_TOKENS, policy_goes_up=True), photo=photo,
                                  consent=consent, video_consent=consent if agreed == photo_consent.VIDEO else None, photos_allowed=tuple(photos) if len(photos) < _given else None,
                                  video=GV.open_studio(pictures, env=os.environ, journal=journal, artifact_store=store, account_id=request.get('user_id')) if with_video else None,
                                  characters=Characters(store, account_id=request['user_id']) if with_video and store is not None and request.get('user_id') else None,          # the gate of the motion library
                                  look=asked.look, look_note='; '.join(n for n in look_notes if n) or None,
                                  photo_note=note or defaulted, ready_hero=ready)
            media_timing.watch(gateway, provider, art_plan.video)          # E13: time only
            media_timing.watch(gateway, getattr(art_plan.video, 'loops', None))          # E13: the moving backgrounds' own provider, when there is one
        return free_game_engine(gateway, build_id=build_id, picture_build_id=pictures, sandbox=remote_executor_from_env(), verification=free_chain,
                                photos=tuple(photos), art_plan=art_plan,
                                owner=_owner_account(request.get('user_id')),         # the owner's account only: the 120,000-character ceiling and the larger answer (game_free.builder.limits_for)
                                nightly=_review_is_nightly(request),         # the picture review runs only for a build the quote says is not the nightly self-test (a missing or unreadable quote: no review)
                                executor_wrapper=(lambda ex: RecordingExecutor(ex, recorder)) if recorder is not None else None,
                                max_repair_rounds=int(os.getenv('OMNI_MAX_REPAIR_ROUNDS', '6')))
    source = None
    mode = 'procedural' if request_is_selftest(request) else art_mode()   # no provider art for the self-test (SELFTEST_NO_PICTURES)
    from .pricing import owner_account       # 'owner' (the owner 2026-12-14): provider art for his account, else procedural
    if mode == 'provider' or (mode == 'owner' and owner_account(request.get('user_id'))):
        from .game_kit.art import ProviderImageSource
        from .providers.image_provider import PostgresSubmissionJournal, build_image_provider, continued_journal
        from . import investor_app
        _v28_pool = investor_app._v28_pool
        # artifact_store: the Google provider keeps every image in durable storage and refuses without it (that refusal
        # would be dropped per role by art.attach and the game would silently play procedurally)
        provider = build_image_provider(os.environ, journal=continued_journal(PostgresSubmissionJournal(_v28_pool), build_id=build_id, picture_build_id=pictures,
                                                                              prefixes=(f'{pictures}:game-art:',)),
                                        artifact_store=getattr(getattr(getattr(getattr(investor_app, '_v28', None), 'engine', None), 'workspace', None),
                                                'storage', None))
        if provider is None:       # OMNI_GAME_ART=provider asked for it: no provider configured is an error, never procedural art
            raise RuntimeError(f'OMNI_GAME_ART={mode} but no image provider is configured; refusing to fall back to procedural art')
        source = ProviderImageSource(provider, build_id=pictures, reuse_stored=pictures != build_id)
        media_timing.watch(gateway, provider)          # E13: time only
    from .attempt_ledger import RecordingExecutor
    recorder = getattr(gateway, 'recorder', None)
    from .remote_sandbox import remote_executor_from_env
    from .investor_app import _verification_executor
    from .game_kit.quality import quality_enabled
    return game_engine(gateway, build_id=build_id, art_source=source,
                       quality=quality_enabled(request.get('user_id')),      # OMNI_GAME_QUALITY=owner: the design contract, the owner's account only
                       sandbox=remote_executor_from_env(),      # the worker has no browser: the game is played in the sandbox's
                       # the game goes through the production verification chain (gateway=None: no model review of a page the
                       # model never wrote as code), game_probe in the place of the site's behaviour plan and click-through
                       verification=lambda game_stage: _verification_executor(None, game_stage=game_stage),
                       executor_wrapper=(lambda ex: RecordingExecutor(ex, recorder)) if recorder is not None else None,
                       max_repair_rounds=int(os.getenv('OMNI_MAX_REPAIR_ROUNDS', '6')))


def execute_live_build_job(build_id: str) -> None:
    from .investor_app import _v28, _v28_pool, _live_components
    from .job_repository import PostgresBuildRepository
    from .preview_runtime import ensure_durable_workspace
    from .quality_gate import assess_repository
    from .security_testing import hostile_repository_scan
    from . import build_checkpoint
    from .capability_repository import PostgresCapabilityRepository
    from .providers.image_provider import PostgresSubmissionJournal, build_image_capability_stage
    from .infrastructure_provisioner import (
        InfrastructureProvisioningService, PostgresInfrastructureBindingRepository)
    from .providers.managed_web_saas import build_managed_web_saas_provisioner

    if _v28_pool is None:
        raise RuntimeError(
            "execute_live_build_job requires OMNI_CREATOR_PERSISTENCE=postgres "
            "in the worker process (this process was not started with it)."
        )
    workspace = _v28.engine.workspace
    jobs = PostgresBuildRepository(_v28_pool)
    # Attempt Ledger: capture the gateway this build uses so its attempt
    # records are persisted whatever terminal path the build takes.
    captured = {}

    def components_factory():
        engine, gateway = _live_components()
        engine = game_engine_for(jobs, build_id, engine, gateway, picture_build_id=build_checkpoint.picture_build_of(_v28_pool, build_id))     # the builder of the build's output profile
        captured['gateway'] = gateway
        return engine, gateway

    recorder = None
    plan_arguments = plan_recorder_arguments(_v28_pool, jobs, build_id)
    # a plan cannot drive a build that is not recorded: the owner's plan-driven build has a recorder whatever this says
    if os.getenv('OMNI_AGENT_RECORDER', '1') != '0' or plan_arguments.get('enforce'):
        # Wave A: a build approved with an execution plan records that plan's
        # DAG (pre-created tasks with real dependencies); others stay reactive.
        from .agent_os.recorder import recorder_for
        recorder = recorder_for(_v28_pool, build_id, **plan_arguments)
    from .job_repository import StaleWorker
    stale = False
    try:
        _run_live_build_job_with_components(build_id, jobs=jobs, workspace=workspace,
                                            components_factory=components_factory, agent_recorder=recorder)
    except StaleWorker as exc:
        # S4.2 (re-review of 73ed4b7): the janitor gave this build to another worker; this run stops where it is --
        # no further paid call, no billing, no transition (each of them is fenced and raised this)
        stale = True
        logging.getLogger(__name__).error('STALE_WORKER_STOPPED build=%s: %s', build_id, exc)
    finally:
        try:
            _persist_build_attempts(_v28_pool, jobs, build_id, captured.get('gateway'))
        except StaleWorker:
            stale = True                      # refused and logged by the ledger itself
        if recorder is not None and recorder.run_id is not None and not stale:
            try:
                with _v28_pool.connection() as conn:
                    row = conn.execute('SELECT status, evidence_json FROM build_jobs WHERE id = %s', (build_id,)).fetchone()
                recorder.finish(status=row[0] if row else 'failed', evidence=row[1] if row else None)
            except Exception:
                logging.getLogger(__name__).warning('agent recorder finish failed for %s', build_id, exc_info=True)
        if not stale:
            try:        # warehouse 156: a FAILED build leaves an incident (OMNI_BUILD_INCIDENTS off = nothing at all)
                from .build_incidents import PostgresIncidentStore, report_failed_build
                report_failed_build(build_id, PostgresIncidentStore(_v28_pool))
            except Exception:
                logging.getLogger(__name__).error('BUILD_INCIDENT_FAILED build=%s', build_id, exc_info=True)


def _read_execution_plan(pool, build_id: str) -> dict | None:
    """The stored plan binding, or None when the build has none. Raises when the lookup itself fails (the caller says so)."""
    with pool.connection() as conn:
        row = conn.execute("SELECT evidence_json -> 'execution_plan' FROM build_jobs WHERE id = %s", (build_id,)).fetchone()
    value = row[0] if row else None
    if isinstance(value, str):
        import json as _json
        value = _json.loads(value)
    return value if isinstance(value, dict) else None


def plan_recorder_arguments(pool, jobs, build_id: str) -> dict:
    """recorder_for's arguments. OMNI_PLAN_DRIVEN off (the default) or another account: the stored plan, recorded only. 'owner'
    and the owner's account: the plan drives the build, and a plan that cannot be read is an error, not a build without one.
    A bad value of the flag fails the build by name (PlanUnavailable) once it is claimed: raised here, it would leave the
    build QUEUED with nobody told."""
    from .feature_flags import plan_driven
    from .pricing import OWNER_ACCOUNT_ID, founder_no_build_limit
    account = None
    try:
        flag_on = plan_driven(OWNER_ACCOUNT_ID)
    except ValueError as exc:
        return {'plan_binding': None, 'enforce': True, 'plan_error': str(exc)}
    if flag_on:
        try:
            request = jobs.get_request(build_id)
        except KeyError:
            request = {}                           # an unknown build: the job itself says so, by name
        except Exception as exc:                   # whose build it is, is not known: never fail another account's for the flag
            return {'plan_binding': execution_plan_binding(pool, build_id), 'enforce': True,
                    'not_driven': f'the account of the build could not be read: {type(exc).__name__}'}
        account = request.get('user_id')
    if not plan_driven(account):
        return {'plan_binding': execution_plan_binding(pool, build_id)}
    from .game_kit.builder import is_game_build
    if is_game_build(request):
        return {'plan_binding': execution_plan_binding(pool, build_id), 'enforce': True, 'not_driven': (
            'a game is built by the game builder; the plan drives the code builder only')}
    try:
        return {'plan_binding': _read_execution_plan(pool, build_id), 'enforce': True,
                'owner_limits': founder_no_build_limit(account)}
    except Exception as exc:
        logging.getLogger(__name__).error('PLAN_NOT_READ build=%s', build_id, exc_info=True)
        return {'plan_binding': None, 'enforce': True,
                'plan_error': f'the approved plan could not be read: {type(exc).__name__}: {exc}'[:300]}


def execution_plan_binding(pool, build_id: str) -> dict | None:
    """The approved plan bound to this build at admission (evidence_json.execution_plan)."""
    try:
        return _read_execution_plan(pool, build_id)
    except Exception:
        logging.getLogger(__name__).warning('execution plan lookup failed for %s', build_id, exc_info=True)
        return None


def _persist_build_attempts(pool, jobs, build_id: str, gateway, *, required: bool = False) -> None:
    """Mandatory before dispatch; final terminal evidence remains best effort."""
    recorder = getattr(gateway, 'recorder', None)
    if recorder is None or not recorder.records:
        return
    try:
        from .attempt_ledger import persist_attempts
        status = jobs.get_status(build_id)
        try:
            request = jobs.get_request(build_id)
        except Exception:
            request = {}
        fenced = getattr(jobs, 'fenced_epoch', None)
        epoch = fenced(build_id) if callable(fenced) else None
        persist_attempts(pool, recorder.records, build_id=build_id,
                         tenant_id=request.get('user_id'), project_id=request.get('internal_project_id'),
                         reservation_id=build_id, final_outcome=getattr(status, 'value', None),
                         require_active_reservation=required, epoch=epoch)
    except Exception as exc:
        logging.getLogger(__name__).exception('attempt ledger write failed for %s', build_id)
        if required:
            from .attempt_ledger import AttemptLedgerUnavailable
            raise AttemptLedgerUnavailable('mandatory attempt ledger write failed') from exc


class BuildGates:
    """The gates the worker installs on a build engine, in the order it installs them (tool engine PR 1,
    docs/design/tool-engine.md section 4). The body was moved unchanged out of _run_live_build_job, so a test can call
    the same install step the worker runs. It is a static method only to keep the body's indentation, and with it every
    negative control that mutates these lines, byte for byte."""

    @staticmethod
    def install(engine, *, build_prompt: str, prompt: str, request: dict, attempt_pool, workspace, gateway) -> str:
        """Install every gate on `engine`; return the build prompt, which some installs extend."""
        from .uploaded_assets import install_main_image
        from .window_catalog import install as install_window_gate   # A2 step 9: approved windows gate the build
        install_window_gate(engine, prompt=build_prompt)
        from .skill_units.gate import install as install_skill_gate   # owner 2026-11-16: skill units block (G3, G4, G6)
        install_skill_gate(engine, 'G3')                              # accessibility
        install_skill_gate(engine, 'G4')                              # performance budget
        install_skill_gate(engine, 'G6')                              # secrets
        install_skill_gate(engine, 'HE')                              # Hebrew: grammar, gender, translationese
        install_skill_gate(engine, 'G10')                             # copy: filler and placeholders
        install_skill_gate(engine, 'G11')                             # links: tel, anchors, address
        for g in ('G1', 'BRAND', 'SHARE'):                            # empty blocks, brand name, share preview
            install_skill_gate(engine, g)
        install_skill_gate(engine, 'G5')                              # rights: every font, image, audio has a known source
        install_skill_gate(engine, 'PRO')                             # professional minimum of a business site
        # #430 carried the gates' checks to the generator only in install_all, which the rehearsal calls and the worker
        # never did: 0 of 5 production specs carried them, and SHARE failed all five (2026-11-19). The same list.
        from .skill_units.gate import WORKER_GATES, carry_rules
        carry_rules(engine, WORKER_GATES)
        if not carries_own_pictures(engine):       # a free-form game carries the customer's picture itself (game_free.builder)
            build_prompt = install_main_image(engine, prompt=build_prompt, pool=attempt_pool,
                                              store=getattr(workspace, 'storage', None),
                                              project_id=request.get('public_project_id'), account_id=str(request['user_id']))
        # G8 (stage F): the product keeps answering under load; warns until it is calibrated
        from .runtime_load import install as install_runtime_load
        install_runtime_load(engine)
        # warehouse 150: a Hebrew or Arabic page is measured in Chromium (direction, forms, numbers, arrows); warns until calibrated
        from .rtl_verify import install as install_rtl_verify
        install_rtl_verify(engine)
        # Warehouse 130 (first slice): an APP's data screens show loading, empty and error, and a server error reaches
        # the customer as a sentence with an action. Decided from the approved request with the route's own test (never
        # on a content-only site); the decision and its reason are in the evidence of every build. Warns until calibrated.
        from .app_states import carry_rule as carry_app_states_rule, install as install_app_states
        install_app_states(engine, prompt=prompt)
        carry_app_states_rule(engine)
        # The owner 2026-12-12: the design-and-code contract of a web app, checked by a tool (flag OMNI_WEBAPP_QUALITY, off by
        # default: then nothing is installed and the spec is unchanged). Warns until calibrated.
        from .app_design import install as install_app_design, carry_rule as carry_app_design_rule
        from .game_kit.builder import is_game_build as _is_game_build
        install_app_design(engine, prompt=prompt, account_id=request.get('user_id'), is_game=_is_game_build(request))
        carry_app_design_rule(engine)
        # E07 stage 3 (OMNI_BUSINESS_KIT, off by default: then nothing is installed): users, organisations and permissions of a
        # business system come from a tested file of the platform, not from a new one in every build.
        from .business_kit import install as install_business_kit
        install_business_kit(engine, contract=request.get('build_contract'), account_id=request.get('user_id'),
                             is_game=_is_game_build(request), history=lambda: workspace.history(request['internal_project_id']))
        # The owner 2026-12-20 ("גוגל יצייר את הכול"), his account only (OMNI_SITE_ART=owner): Google draws the hero a site lacks, the brand
        # symbol of a site with no logo kit and the share scene. Before the asset plan, so a generated hero is placed like any other. Any other
        # account, or the flag off: nothing runs and no provider is built (site_art.install returns at once).
        from . import site_art
        _site_build = getattr(getattr(engine, 'core', engine), 'site_art_build_id', None)   # set by _run_live_build_job; no id, no pictures
        if not _site_build:                                  # it decides itself: the owner, the flag on; an unreadable flag is reported, not raised (review of #856)
            site_art.no_build_id(engine, request, build_prompt)                      # the owner's build with no id: nothing is asked, and the evidence says why
        _own_build = getattr(getattr(engine, 'core', engine), 'site_art_own_build_id', None) or _site_build
        from .stage_routing import request_is_selftest
        if request_is_selftest(request):
            _site_build = None            # no site pictures for the self-test (SELFTEST_NO_PICTURES)
        if _site_build and site_art.site_art_enabled(request.get('user_id')):
            from .image_prompt import gateway_translator as _site_translator
            from .providers.image_provider import PostgresSubmissionJournal as _SiteJournal, build_image_provider as _site_provider, continued_journal
            from . import investor_app as _site_app
            _site_provider = media_timing.watched(gateway, _site_provider)          # E13: time only
            from .rights_product import picture_provider
            build_prompt = site_art.install(
                engine, request=request, prompt=build_prompt, build_id=_site_build, translate=_site_translator(gateway),
                provider_factory=lambda: picture_provider(engine, _site_provider(os.environ, journal=continued_journal(
                    _SiteJournal(getattr(_site_app, '_v28_pool', None)), build_id=_own_build, picture_build_id=_site_build, prefixes=(f'{_site_build}:site-art:',)),
                                                        artifact_store=getattr(workspace, 'storage', None))),
                store=getattr(workspace, 'storage', None),        # the build's English line, kept so a re-queued attempt asks the same
                # what the planner's own pictures of this build already cost counts in the build cap; read only, after the owner check above
                planner_spend=lambda _bid: _site_planner_spend(_site_app, _own_build),     # its own rows: they hold the ones it took over
                classify=site_art.gateway_classifier(gateway))    # the business type when the catalogue names none (validated, bounded)
        # A4 (the owner 2026-11-16, stage D): one asset plan -- every image, uploaded or generated, has one place
        from .a4 import install as install_asset_plan
        build_prompt = install_asset_plan(engine, prompt=build_prompt)
        from .photo_picker import install as install_chosen_photos      # 2026-11-30: the customer's Unsplash photos
        install_chosen_photos(engine, build_prompt)
        # production 2026-11-16 ("148 דלתות"): no raw 148ai-asset:// address reaches the browser (a broken image)
        from .asset_markers import install as install_asset_marker_gate
        install_asset_marker_gate(engine)
        # Warehouse 148: the actions of the built page (links, anchors, buttons, the menu, the forms, the phone, WhatsApp and
        # e-mail addresses) are clicked in Chromium and must do something; warns until calibrated. Installed after every
        # gate that can fail a build (G-APPLE warns and its own rule keeps it last) on purpose: it costs two sandbox browser runs, so it runs only on a round that all of them passed
        # (in warn mode: once per build). The cost is said in omni_prod/click_flow.py.
        from .game_kit.builder import is_game_build as _is_game
        getattr(engine, 'core', engine).flow_applicable = not _is_game(request)    # a game is played by game_probe, not clicked
        from .click_flow import install as install_click_flow
        install_click_flow(engine, prompt=prompt)
        # G-APPLE (the owner 2026-11-17): the design contract is locked and the gate installed LAST, right before the
        # build; it warns until it is calibrated. Its two reviewers use the build's own routed, budgeted gateway.
        from .g_apple import install as install_apple_gate
        from .attempt_ledger import TaskTaggedGateway as _ReviewGateway
        from .game_kit.builder import is_game_build
        build_prompt = install_apple_gate(engine, prompt=build_prompt, applicable=not is_game_build(request),   # a game has no web design contract
                                          gateway=_ReviewGateway(getattr(gateway, '_inner', gateway), 'review'))
        return build_prompt


install_build_gates = BuildGates.install


def _site_planner_spend(app, build_id, *, repository=None):
    """(pictures, USD) the capability planner's image requirements of `build_id` already cost: site_art's build cap counts them. Read only.
    `repository` is for tests (rows in the shape PostgreSQL returns); the worker passes none and the build's own pool is used."""
    from . import site_art
    from .capability_repository import PostgresCapabilityRepository, build_image_spend
    repository = repository if repository is not None else PostgresCapabilityRepository(getattr(app, '_v28_pool', None))
    return build_image_spend(repository, build_id, picture_cap=site_art.MAX_IMAGE_USD)


def _run_live_build_job_with_components(build_id: str, *, jobs, workspace, components_factory,
                                        agent_recorder=None) -> None:
    from .investor_app import _v28, _v28_pool
    from .quality_gate import assess_repository
    from .security_testing import hostile_repository_scan
    from .preview_runtime import ensure_durable_workspace
    from .capability_repository import PostgresCapabilityRepository
    from .providers.image_provider import PostgresSubmissionJournal, build_image_capability_stage
    from .infrastructure_provisioner import (
        InfrastructureProvisioningService, PostgresInfrastructureBindingRepository)
    from .providers.managed_web_saas import build_managed_web_saas_provisioner
    from .spec_repository import PostgresSpecRepository
    from .build_announcement import FailureWitness, announce_if_failed
    from .conversation.store import PostgresConversationStore, schema_ready
    # warehouse 77c (owner 2026-11-16): a failed build is said in the conversation, with one action
    witness = FailureWitness(jobs)
    try:
        _run_live_build_job(
            build_id,
            jobs=witness,
            platform=_v28,
            workspace=workspace,
            components_factory=components_factory,
            quality_fn=assess_repository,
            security_fn=hostile_repository_scan,
            min_quality=int(os.getenv('OMNI_MIN_QUALITY_SCORE', '80')),
            # M5 Task 9: when an image provider is configured, media.image.generate
            # (product icon / brand visual) is routed, executed, stored and verified;
            # otherwise the requirement stays explicitly NOT_CONFIGURED.
            capability_stage=build_image_capability_stage(
                env=os.environ, repository=PostgresCapabilityRepository(_v28_pool),
                artifact_store=getattr(workspace, 'storage', None),
                journal=PostgresSubmissionJournal(_v28_pool),
                worker_id=f'{socket.gethostname()}:{os.getpid()}',
            ),
            # M5 Task 6/7: contract-bound builds need their generated-app
            # infrastructure LIVE. Without OMNI_GENAPP_* configuration this is an
            # explicit NOT_CONFIGURED provisioner and the build fails closed.
            infrastructure_stage=InfrastructureProvisioningService(
                provisioner=build_managed_web_saas_provisioner(),
                repository=PostgresInfrastructureBindingRepository(_v28_pool),
            ),
            infrastructure_environment=os.getenv('OMNI_GENAPP_BUILD_ENVIRONMENT', 'preview'),
            # Checked after the job is claimed, so a misconfigured worker fails
            # the build (and releases its credits) instead of leaving it QUEUED
            # with credits reserved forever.
            preflight=lambda: ensure_durable_workspace(workspace, purpose='Durable async build'),
            spec_repo=PostgresSpecRepository(_v28_pool),
            agent_recorder=agent_recorder,
            attempt_pool=_v28_pool,
        )
    finally:
        conversation = PostgresConversationStore(_v28_pool) if _v28_pool is not None and schema_ready(_v28_pool) else None
        announce_if_failed(witness, conversation=conversation, request=_safe_request(jobs, build_id), build_id=build_id)


def _safe_request(jobs, build_id):
    try:
        return jobs.get_request(build_id)
    except Exception:
        logging.getLogger(__name__).exception('BUILD_FAILED_NOT_ANNOUNCED build=%s: the job request is unreadable', build_id)
        return None


# --------------------------------------------------------------------------
# M4: natural-language product modification (candidate build + gates)
# --------------------------------------------------------------------------
#
# Structurally this is `_run_live_build_job`'s M4 sibling: same claim
# (transition_running, conditional on QUEUED -> duplicate-delivery safe),
# same shape of exception handling (billing resolved from the real spend
# ledger, terminal status always written even on a worker crash), same
# evidence-dict convention. What's different: a modification's source is an
# *existing* ProjectVersion + its M4B-durable ProductSpec (never "the
# project's latest spec" -- see spec_repository.py's module docstring),
# gates run through CandidateModificationEngine (M4C/D/E) instead of
# evaluate_release_gates(), and the candidate this produces is deliberately
# NOT committed to project_versions here -- see modification_repository.py's
# complete()/accept() for why (the M4 concurrency requirement depends on it).

def resolve_modification_billing(subscriptions, *, modification_id: str, billable: bool,
                                 spent: Decimal, external_calls: int) -> str:
    """The classification-driven counterpart to resolve_billing(): whether a
    modification is free is a *product policy* decision already made by
    ChangeAssessment.billable (change_policy.py) -- system_bug/
    missing_requirement/ambiguous are free regardless of real spend incurred
    producing them, change_request settles for the real spend actually
    incurred, exactly as a build does. `subscriptions.reserve()` is called
    at request-creation time (investor_app.py) before classification is
    known, so it always reserves as billable; this is what turns that
    reservation into a real charge or a full refund once the real
    classification exists. Used only on the *normal* completion path, where
    a real ChangeAssessment exists -- the exception path (worker crashes
    before classification even runs) has no billable signal to key off and
    falls back to resolve_billing()'s spend-triggered rule instead."""
    if billable:
        subscriptions.settle(build_id=modification_id, actual_provider_cost_usd=spent)
        return 'settled'
    subscriptions.release(build_id=modification_id)
    return 'released'


MEASUREMENT_SCHEMA = 'change-measurement/1'


def change_measurement(gateway, *, action_type: str, account_id: str | None, project_id: str | None) -> dict:
    """The owner, 2026-11-29: "measure every change, so we know how to estimate the customer's cost in the future".
    What ONE customer-initiated change (a modification, a free repair, a screenshot fix) cost us, written into the
    change's own evidence (modification_requests.evidence_json['measurement']) next to the account and project it
    belongs to. The credits it charged are on the change's reservation (credit_reservations: account_id, project_id,
    credits_reserved, status), the one record of credits; the owner's usage query joins them.

    `provider_cost_usd` is the MEASURED cost only: provider-reported, or reported tokens x the catalog price, or a true
    zero when no external call was made. Anything else is None with `cost_basis` 'estimated': never 0, never the
    authorized worst case relabelled as a cost (that ledger, `authorized_usd`, is what the settlement still uses and is
    kept here only as the estimate). A gap named by cost_data_missing also makes the cost unmeasured."""
    spent, calls = spend_snapshot(gateway)
    gaps = cost_data_missing(gateway)
    cost, basis = None, 'UNKNOWN'
    if calls == 0 and not gaps:
        cost, basis = Decimal('0'), 'NO_EXTERNAL_CALLS'
    elif not gaps:
        ledger = getattr(gateway, 'usage', None) if gateway is not None else None
        if isinstance(ledger, ProviderUsageLedger):
            cost = ledger.actual_external_cost_usd(authorized_external_calls=calls)
            basis = 'PROVIDER_REPORTED'
        if cost is None:
            cost, detail = metered_llm_cost(gateway, calls)
            basis = detail['llm']
    return {
        'schema': MEASUREMENT_SCHEMA, 'action_type': action_type, 'account_id': account_id, 'project_id': project_id,
        'provider_cost_usd': None if cost is None else str(cost),
        'cost_basis': 'measured' if cost is not None else 'estimated',
        'cost_basis_detail': basis,
        'authorized_usd': str(spent) if calls else None,
        'external_model_calls': calls,
        'unmeasured_items': len(gaps),
    }


def _measurement_action(outcome) -> str:
    """screenshot_fix; repair (the free classes: system_bug, missing_requirement); modification (everything else)."""
    if getattr(outcome, 'kind', 'change') == 'shot_fix':
        return 'screenshot_fix'
    return 'repair' if outcome.assessment.category in ('system_bug', 'missing_requirement') else 'modification'


# A change request (modification_requests) can end FAILED with a code of its own: every check passed but the repair left
# the repository exactly as it was. Not a build code; app.js says it in modErrCodes.
NO_CHANGE_PRODUCED = 'no_change_produced'
NO_CHANGE_PRODUCED_MESSAGE = ('every check passed, but the repair left the repository unchanged (every repair was '
                              'discarded); there is no candidate to review')

_MODIFICATION_STATUS_MAP = {
    'needs_clarification': 'NEEDS_CLARIFICATION',
    'ready_for_review': 'READY_FOR_REVIEW',
    'failed': 'FAILED',
}


def _run_modification_job(modification_id: str, *, jobs, spec_repo, workspace, subscriptions,
                          components_factory, quality_fn, security_fn, rights_engine,
                          game_edit_factory=None,
                          min_quality: int = 80, preflight=None, control_jobs=None, shot_records=None) -> str | None:
    """Returns the terminal status written, or None if nothing was done
    (unknown modification id / already claimed by another delivery)."""
    try:
        request = jobs.get_request(modification_id)
    except KeyError:
        return None
    if _project_deleted(jobs, modification_id):
        subscriptions.release(build_id=modification_id)
        return None
    if not jobs.transition_running(modification_id):
        return None  # duplicate delivery / already handled: idempotent no-op

    project_id = request['project_id']
    source_version_id = request['source_version_id']
    gateway = None
    change_binding = None
    shot_billing = shot_credits = None
    memory_evidence: dict = {}
    from .conversation.memory import effective_project_memory_mode
    memory_mode = 'off'

    try:
        if preflight is not None:
            preflight()
        # OMNI_RIGHTS_BY_MEANING: the decision recorded for this followup before the change was admitted (rights_product.py)
        from . import rights_product
        from .shot_fix import carries_mark
        meaning = None if carries_mark(request['followup']) else rights_product.for_worker(request, request['followup'], project_key=project_id)
        if meaning is not None:
            request = {**request, 'rights_evidence': rights_product.without_item(request['rights_evidence'])}
            rights_engine = rights_product.RecordedRights(meaning)
        # project memory (M2): an unknown OMNI_PROJECT_MEMORY value raises here and the change ends FAILED, loudly. `record`
        # (and `inject`, which is `record` until M3/M4) stores the digest's sha256, size and sections, never its text.
        memory_mode = effective_project_memory_mode(request['user_id'])     # the owner's account only (#836)
        memory_evidence = _project_memory_evidence(memory_mode, getattr(workspace, 'pool', None), subject=modification_id,
                                                   internal_key=project_id, version_id=source_version_id)
        from . import shot_fix as SF
        if SF.carries_mark(request['followup']):
            # decided BEFORE the engine runs, inside this handler: a billing flag the host does not know (it raises) or a
            # reservation that cannot be read ends the row FAILED with the reservation released, never RUNNING for ever
            shot_billing = SF.billing()
            shot_credits = subscriptions.reserved_credits(build_id=modification_id)
        source_version = workspace.get(project_id=project_id, version_id=source_version_id)
        repository = source_version.repository()
        from .game_free.continue_game import the_request
        from .pricing import owner_account as _is_owner
        # request['words'] is what the customer wrote. The mark of an addition is not a request: its words, and the rights evidence recorded with them, are the ones of the
        # change that asked for the plan. A reader of the request's text (the rights decision too) reads request['words'], never request['followup'] of a mark.
        request = the_request(request, repository, jobs.get_request, owner=_is_owner(request['user_id']))
        addition = rights_product.is_mark(request['followup'])
        if addition:
            meaning = rights_product.for_original(request['words'], request['rights_evidence'], account_id=request['user_id'], project_key=project_id,
                                                  store=getattr(workspace, 'storage', None))          # with the store: a description written again is the same on the next try
            if meaning is not None:
                request = {**request, 'rights_evidence': rights_product.without_item(request['rights_evidence'])}
                rights_engine = rights_product.RecordedRights(meaning)
        try:
            spec = spec_repo.get(source_version_id, project_id)
        except SpecNotFound as exc:
            # Real, expected failure mode (not a worker_exception): a version
            # committed before migration 016 / M4B has no stored spec, and
            # M4B's whole point is never guessing "the latest spec" instead.
            raise RuntimeError(
                f'version {source_version_id!r} has no stored ProductSpec (pre-M4B); '
                f'it cannot be modified through this pipeline: {exc}'
            ) from exc

        classifier, repairer, evolver, executor, gateway = components_factory()
        if meaning is not None:
            meaning.tell(gateway)
        # the owner's full page (site_content/full_page.py): a change is judged by the same gate as the build
        from .site_content.full_page import guard_modification, platform_files_of
        executor = guard_modification(executor, repository=repository, followup=request['followup'],
                                      account_id=request['user_id'])
        platform_files = platform_files_of(executor)
        from .site_content.full_page import scope_the_classifier
        scope_the_classifier(executor, classifier)
        change_binding = bind_founder_change_request(gateway, request)   # the owner 2026-11-26 (founder only)
        # Requirements-aware behavioural acceptance for the change too.
        from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
        from .behavior_acceptance import bind_account
        bind_account(executor, request.get('user_id'))
        acceptance_target = find_in_chain(executor, BehaviorAcceptanceExecutor)
        scope_pool = getattr(workspace, 'pool', None)
        if acceptance_target is not None and scope_pool is not None:
            acceptance_target.scope = contract_scope_for_version(scope_pool, project_id=project_id,
                                                                 version_id=source_version_id)
        from .business_kit import guard_change             # E07 stage 3: a product with the kit keeps it whole and in use
        executor = guard_change(executor, repository, history=lambda: workspace.history(project_id))
        # Autonomous completion §5: a change can be stopped and shows its live
        # log, like a build (heartbeat at every step boundary).
        control = None
        if control_jobs is not None:
            control = change_control_for(control_jobs, modification_id, request)
            if hasattr(gateway, 'on_progress'):
                gateway.on_progress = control.progress          # a streamed byte is movement for the long run; every other change ignores it
            if hasattr(gateway, 'before_call'):
                gateway.before_call = control.before_model_call
                gateway.time_left = control.time_left   # review of #645 (S2)
            executor = ControlledExecutor(executor, control)
            control.log('phase', 'מתחיל לעבד את בקשת השינוי')
            control.checkpoint()
        engine = CandidateModificationEngine(
            classifier=classifier, repairer=repairer, executor=executor, evolver=evolver,
            quality_fn=quality_fn, security_fn=security_fn, rights_engine=rights_engine,
            min_quality=min_quality,
            shot_records=None if shot_records is None else (lambda *ref: shot_records(request, *ref)),
            platform_files=platform_files,
        )
        # A free-form game gets the game's own road (game_free/edit.py) when OMNI_GAME_FREE_EDIT allows it; the factory answers None for everything
        # else (flag off, not a free game, a screenshot fix), and then the engine above is the one that runs, exactly as before.
        game_engine = None if game_edit_factory is None else game_edit_factory(
            repository=repository, request=request, gateway=gateway, modification_id=modification_id, control=control,
            quality_fn=quality_fn, security_fn=security_fn, rights_engine=rights_engine, min_quality=min_quality)
        if game_engine is not None:
            engine = game_engine
        if meaning is not None and addition:          # the pictures and clips of an addition are bought in a change: their descriptions are looked at as a build's are
            from types import SimpleNamespace
            engine.watch_pictures = lambda state: meaning.watch_pictures(SimpleNamespace(game_state=state), None, gateway)
        rights_evidence = _rights_evidence_from_dicts(request['rights_evidence'])
        outcome = engine.propose(
            spec=spec, repository=repository, followup=request['followup'],
            target_markets=request['target_markets'], rights_evidence=rights_evidence,
        )
        executor = getattr(engine, 'executor', None) or executor      # the game road's own chain (the same object as `executor` on the general road)
        if meaning is not None:
            meaning.finish_change(outcome)
        # visual_qa.motion (S-1): the gates ran inside propose(); the pass runs only on a candidate that is kept as a version
        # for review (ready_for_review), never after a failed quality, security or rights gate and never on no_change.
        if outcome.status == 'ready_for_review':
            from .visual_qa import motion_after_saved_version
            motion = motion_after_saved_version(executor, getattr(outcome, 'candidate_repository', None) or {},
                                               bool(getattr(getattr(outcome, 'report', None), 'passed', False)))
        else:
            from .visual_qa import motion_not_run
            motion = motion_not_run(f'the modification is not kept for review (status {outcome.status}): '
                                    'the motion pass runs only on a saved version')
        status = _MODIFICATION_STATUS_MAP.get(outcome.status)
        if status is None:
            # CandidateModificationEngine.propose() never actually returns
            # 'change_request_not_supported' (see its docstring); this is a
            # contract-violation guard, not a real code path.
            raise RuntimeError(f'unexpected CandidateModificationEngine outcome status: {outcome.status!r}')
    except BuildCancelled as exc:
        spent, calls = spend_snapshot(gateway)
        billing = resolve_billing(subscriptions, build_id=modification_id, ready=False, spent=spent, external_calls=calls)
        jobs.complete(
            modification_id, project_id=project_id, status='CANCELLED',
            error_code='cancelled_by_user', error_message=str(exc)[:500],
            evidence_json={'billing': billing, 'provider_spend_usd': str(spent),
                           'provider_usage': provider_usage_evidence(gateway),
                           'external_model_calls': calls, 'provider_spend_basis': SPEND_BASIS,
                           'model_budget_binding': change_binding, 'cost_data_missing': cost_data_missing(gateway),
                           **memory_evidence, **_addition_evidence(exc),
                           'measurement': change_measurement(gateway, action_type='modification',
                                                             account_id=request['user_id'], project_id=project_id)},
        )
        return 'CANCELLED'
    except Exception as exc:
        spent, calls = spend_snapshot(gateway)
        billing = resolve_billing(subscriptions, build_id=modification_id, ready=False, spent=spent, external_calls=calls)
        jobs.complete(
            modification_id, project_id=project_id, status='FAILED',
            error_code=failure_code(exc), error_message=f'{type(exc).__name__}: {exc}'[:2000],
            evidence_json={'billing': billing, 'provider_spend_usd': str(spent),
                           'provider_usage': provider_usage_evidence(gateway),
                           'external_model_calls': calls, 'provider_spend_basis': SPEND_BASIS,
                           'model_budget_binding': change_binding, 'cost_data_missing': cost_data_missing(gateway),
                           **memory_evidence, **_addition_evidence(exc),
                           'measurement': change_measurement(gateway, action_type='modification',
                                                             account_id=request['user_id'], project_id=project_id)},
        )
        raise

    spent, calls = spend_snapshot(gateway)
    evidence = outcome.to_evidence_dict()
    evidence['provider_usage'] = provider_usage_evidence(gateway)
    evidence['provider_spend_usd'] = str(spent)
    evidence['external_model_calls'] = calls
    evidence['provider_spend_basis'] = SPEND_BASIS
    evidence['model_budget_binding'] = change_binding
    evidence['cost_data_missing'] = cost_data_missing(gateway)
    evidence['measurement'] = change_measurement(
        gateway, action_type=_measurement_action(outcome), account_id=request['user_id'], project_id=project_id)
    if meaning is not None:
        evidence.update(meaning.evidence())
    evidence['visual_qa'] = {'motion': motion}        # a modification stores no other visual evidence today
    evidence.update(memory_evidence)
    if memory_mode != 'off' and status == 'READY_FOR_REVIEW':      # a change that produced a candidate: what it ADDED, for a later check (M4)
        evidence.update(_modification_fix_marks_evidence(
            memory_mode, modification_id=modification_id, source_repository=outcome.source_repository,
            candidate_repository=outcome.candidate_repository, spec=spec, acceptance_ids=outcome.assessment.acceptance_ids))

    error_code = error_message = None
    if status == 'FAILED' and outcome.gates is not None and outcome.gates.passed:
        # Warehouse 70 (review of #574, S2): the engine fails a free repair whose candidate is the unchanged original even
        # though every gate passed (modification_engine.propose). There is no blocking gate to name, and the row used to
        # be written with no code and no message -- the customer read the generic line and the owner's block was empty.
        error_code, error_message = NO_CHANGE_PRODUCED, NO_CHANGE_PRODUCED_MESSAGE
    elif status == 'FAILED' and outcome.gates is not None:
        error_code, error_message = outcome.gates.blocking_gate, outcome.gates.detail
        if str(outcome.gates.detail or '').startswith('shot_fix:'):
            # a refused screenshot fix: the code is stored and the routes word it in the customer's language; no text of ours
            error_code, error_message = outcome.gates.detail, None
    elif status == 'FAILED':
        error_code, error_message = 'verification_failed', 'candidate did not pass sandbox verification'

    if outcome.kind != 'shot_fix':
        # every other modification keeps main's order exactly (payments are frozen by the owner): billing, then the row
        evidence['billing'] = resolve_modification_billing(
            subscriptions, modification_id=modification_id, billable=outcome.billable, spent=spent, external_calls=calls)
        jobs.complete(
            modification_id, project_id=project_id, status=status,
            classification=outcome.assessment.category, classification_reason=outcome.assessment.reason,
            billable=outcome.billable,
            candidate_repository=outcome.candidate_repository if status == 'READY_FOR_REVIEW' else None,
            candidate_spec=outcome.candidate_spec if status == 'READY_FOR_REVIEW' else None,
            repair_rounds=outcome.repair_rounds, evidence_json=evidence,
            error_code=error_code, error_message=error_message,
        )
        return status

    # K1 (review of 51591f5), for a screenshot fix only: the row used to be completed AFTER the reservation was settled or
    # released, and outside any handler. A completion the database refused left the row RUNNING for ever with its reservation
    # already settled and no result. Now the result is written FIRST (its billing word is decided by `billable` alone), the
    # reservation follows it, and a completion that fails ends the row FAILED with the reservation released, logged loudly.
    log = logging.getLogger(__name__)
    if outcome.billable:
        # the owner, 2026-11-29: the apply is free to the customer while the billing flag is measure_only. The reservation was
        # admitted with 0 credits (investor_app._apply_credits) and is still SETTLED, so the build's real provider cost is
        # written on it; the evidence carries what the customer was charged here and what it cost us in `measurement`. A reservation made before this change
        # (30 credits) is the one case the worker does not rewrite.
        evidence.update(SF.apply_measured(shot_billing, shot_credits))   # the cost is evidence['measurement'], only
    else:
        evidence['billing'] = 'released'
    try:
        jobs.complete(
            modification_id, project_id=project_id, status=status,
            classification=outcome.assessment.category, classification_reason=outcome.assessment.reason,
            billable=outcome.billable,
            candidate_repository=outcome.candidate_repository if status == 'READY_FOR_REVIEW' else None,
            candidate_spec=outcome.candidate_spec if status == 'READY_FOR_REVIEW' else None,
            repair_rounds=outcome.repair_rounds, evidence_json=evidence,
            error_code=error_code, error_message=error_message,
        )
    except Exception as exc:
        log.exception('MODIFICATION_RESULT_NOT_SAVED id=%s status=%s', modification_id, status)
        try:
            subscriptions.release(build_id=modification_id)
        finally:
            jobs.complete(
                modification_id, project_id=project_id, status='FAILED', error_code='result_not_saved',
                error_message=f'{type(exc).__name__}'[:500],
                evidence_json={**memory_evidence, 'billing': 'released', 'provider_spend_usd': str(spent), 'external_model_calls': calls,
                               'provider_spend_basis': SPEND_BASIS, 'model_budget_binding': change_binding,
                               'cost_data_missing': cost_data_missing(gateway), 'result_not_saved': type(exc).__name__,
                               'measurement': change_measurement(gateway, action_type=_measurement_action(outcome),
                                                                 account_id=request['user_id'], project_id=project_id)},
            )
        raise
    try:
        resolve_modification_billing(subscriptions, modification_id=modification_id, billable=outcome.billable, spent=spent,
                                     external_calls=calls)
    except Exception:
        # the row already says what it says: it must not claim a settlement that did not happen. The reservation is given
        # back, the evidence says so, and the failure is loud; the saved result stays.
        log.exception('MODIFICATION_BILLING_NOT_SETTLED id=%s billable=%s', modification_id, outcome.billable)
        for what, act in (('release', lambda: subscriptions.release(build_id=modification_id)),
                          ('mark', lambda: jobs.mark_billing(modification_id, 'not_settled'))):
            try:
                act()
            except Exception:
                log.exception('MODIFICATION_BILLING_NOT_SETTLED_%s_FAILED id=%s', what.upper(), modification_id)
    return status


def game_edit_engine_for(*, repository, request, gateway, modification_id, control, quality_fn, security_fn, rights_engine, min_quality):
    """The engine of a change to a free-form game (game_free/edit.py), or None. None means the general change road runs exactly as it always did:
    the version is not a free game, it is a screenshot fix (its own road), or OMNI_GAME_FREE_EDIT does not allow this account (`off` by default;
    `owner` is the owner's account, pricing.owner_account; any other value raises, but only for a free game)."""
    from .game_free import edit as GE
    if not GE.is_free_game(repository):
        return None
    from . import shot_fix as SF
    if SF.carries_mark(request['followup']):
        return None
    from .game_free.flag import edit_enabled
    if not edit_enabled(request.get('user_id')):
        return None
    from .attempt_ledger import RecordingExecutor
    from .investor_app import _verification_executor
    from .pricing import owner_account as _owner_account
    from .remote_sandbox import remote_executor_from_env
    recorder = getattr(gateway, 'recorder', None)

    def wrap(chain):                   # the order of the general road: the recorder inside, the stop order outside
        chain = RecordingExecutor(chain, recorder) if recorder is not None else chain
        return ControlledExecutor(chain, control) if control is not None else chain
    sandbox, is_owner = remote_executor_from_env(), _owner_account(request.get('user_id'))
    from .game_free import continue_game as CG
    art_plan = None
    if CG.enabled(is_owner):          # OMNI_GAME_CONTINUE=owner: the one road of a change that may buy pictures (an approved addition)
        from . import investor_app
        from .modification_repository import PostgresModificationRepository
        from .providers.image_provider import PostgresSubmissionJournal
        art_plan = CG.art_plans(gateway, account_id=request.get('user_id'), rows=lambda: PostgresSubmissionJournal(getattr(investor_app, '_v28_pool', None)),
                                standing=lambda journal: PostgresModificationRepository(getattr(investor_app, '_v28_pool', None)).addition_standing(request['project_id'], journal, request['source_version_id']),
                                store=getattr(getattr(getattr(getattr(investor_app, '_v28', None), 'engine', None), 'workspace', None), 'storage', None))
    return GE.FreeGameEditEngine(gateway, modification_id=modification_id, verification=lambda stage: _verification_executor(None, game_stage=stage),
                                 sandbox=sandbox, executor_wrapper=wrap, owner=is_owner,
                                 max_repair_rounds=3, quality_fn=quality_fn, security_fn=security_fn, rights_engine=rights_engine, min_quality=min_quality, art_plan=art_plan, control=control, words=request.get('words'))


def shot_record_lookup(pool):
    """Warehouse 124: where an exact screenshot fix comes from at apply time -- the SERVER's own record of the round, never the
    followup's text (B1 of the review of ebd09fd). A modification's followup names a fix as `<project id>:<fingerprint>`; this
    finds the record in the project's conversation, and only when (1) the project id and the modification's owner give exactly
    the modification's own project key (a customer's reference cannot reach another account's or another project's record),
    (2) the message holding the record is the owner's, and (3) the record was read on the very version the change starts from."""
    def lookup(request: dict, public_project_id: str, fingerprint: str):
        from . import shot_fix as SF
        from .account_tenant import AccountService
        from .conversation.store import PostgresConversationStore
        if AccountService.internal_project_key(owner_id=request['user_id'], project_id=public_project_id) != request['project_id']:
            return None
        return SF.stored_fix(PostgresConversationStore(pool).messages_for(public_project_id, limit=1000),
                             account_id=request['user_id'], version_id=request['source_version_id'], fingerprint=fingerprint)
    return lookup


def execute_modification_job(modification_id: str) -> None:
    from .investor_app import _v28, _v28_pool, _modification_components
    from .modification_repository import PostgresModificationRepository
    from .preview_runtime import ensure_durable_workspace
    from .quality_gate import assess_repository
    from .security_testing import hostile_repository_scan
    from .spec_repository import PostgresSpecRepository

    if _v28_pool is None:
        raise RuntimeError(
            "execute_modification_job requires OMNI_CREATOR_PERSISTENCE=postgres "
            "in the worker process (this process was not started with it)."
        )
    workspace = _v28.engine.workspace
    _run_modification_job(
        modification_id,
        jobs=PostgresModificationRepository(_v28_pool),
        spec_repo=PostgresSpecRepository(_v28_pool),
        workspace=workspace,
        subscriptions=_v28.subscriptions,
        components_factory=_modification_components,
        quality_fn=assess_repository,
        security_fn=hostile_repository_scan,
        rights_engine=_v28.rights,
        min_quality=int(os.getenv('OMNI_MIN_QUALITY_SCORE', '80')),
        preflight=lambda: ensure_durable_workspace(workspace, purpose='Natural-language product modification'),
        control_jobs=__import__('omni_prod.build_control', fromlist=['ModificationJobs']).ModificationJobs(_v28_pool),
        shot_records=shot_record_lookup(_v28_pool),
        game_edit_factory=game_edit_engine_for,
    )


# --------------------------------------------------------------------------
# M3: real running preview
# --------------------------------------------------------------------------

from .preview_jobs import (  # noqa: E402,F401  the queue and the other modules read these names here
    _run_preview_launch, _run_preview_stop, _teardown, execute_preview_launch, preview_probe_host, preview_runtime_host,
    stop_preview_task)


# The build contract that produced a version (directly, or through a chain of
# promoted modifications) decides the demand-driven acceptance scope. Read from
# the immutable contract, never from generated files.
#
# Lineage (2026-11-26). A version has at most ONE origin, so the walk is a single chain and its answer does not depend
# on row order. The first rule that applies names the origin:
#   1. a promoted change (modification_requests.promoted_version_id): the version the change was proposed on
#      (source_version_id). The change was built and judged on that version (execute_modification), also when it was
#      accepted with force on top of another head.
#   2. a restore, a rollback or an undo: the earliest EARLIER version of the SAME project with the SAME
#      repository_sha256. workspace.restore() commits the target's files unchanged and the checksum is computed from
#      the files alone (workspace._checksum), so equal content has an equal value. Which version was restored is not
#      stored anywhere else.
# A version neither rule covers has NO origin and, unless it is itself a build's result, no contract: the strict floor
# applies. parent_id is never followed -- it is the project's head at commit time, not where the content came from.
# The walk ends at the first version that is the result of a build (build_jobs.result_version_id) with a contract of
# this project; that contract gives the scope. 64 steps at most; past that, and for a cycle, there is no contract.
#
# Cost. `contracted` (this project's builds that have a contract) is read once per lookup; it is the last WITH item so
# that the three parameters stay in the caller's order (WITH RECURSIVE lets an earlier item refer to a later one).
# Each step computes its origin once (OFFSET 0 keeps the planner from copying the lateral subquery into both the
# filter and the output) and asks rule 2 only when rule 1 gave nothing. Rule 1 scans modification_requests and rule 2
# scans project_versions: neither has an index for it yet (a migration needs the owner's word). ORDER BY l.depth is a
# second guard: while the walk ends at the first build, only its last row can have a contract.
#
# History. Before #530 only rule 1 existed, so a version made by an undo or a rollback had no contract and a
# content site was judged on the strict floor (verify-replay run 45607249874: v_88812e8a4066448e and
# v_8fd6c2ad3b174200 required auth/role/data_* although their build, bld_c35b8332, was an approved content site).
# Two fixes followed parent_id and were wrong, both found by review:
#   - #530 (merged as 5bcfefe on 2026-11-26; no release had followed it when this replaced it) followed it for every
#     version: a data app restored after a later content-site build of the same project took the content site's
#     contract, with auth, role and data checks waived, and a change accepted with force had two edges at the same
#     depth, so LIMIT 1 picked one arbitrarily;
#   - the next version (never merged) kept it as a last rule: a build commits its version before it records
#     result_version_id (_run_live_build_job: commit, then jobs.transition). A job killed in between (queue timeout,
#     restart, the reaper) leaves a version with no build row, and parent_id lent it the PREVIOUS build's contract --
#     weaker than before #530, when it had none.
_CONTRACT_LINEAGE_SQL = """
WITH RECURSIVE lineage(version_id, depth) AS (
    SELECT %s::text, 0
    UNION ALL
    SELECT o.origin, l.depth + 1
    FROM lineage l
    LEFT JOIN project_versions v ON v.id = l.version_id
    CROSS JOIN LATERAL (
        SELECT COALESCE(
            (SELECT min(m.source_version_id) FROM modification_requests m WHERE m.promoted_version_id = l.version_id),
            (SELECT e.id FROM project_versions e
              WHERE e.project_id = v.project_id AND e.repository_sha256 = v.repository_sha256
                AND (e.created_at, e.id) < (v.created_at, v.id)
              ORDER BY e.created_at, e.id LIMIT 1)
        ) AS origin
        WHERE NOT EXISTS (SELECT 1 FROM contracted b WHERE b.version_id = l.version_id)
        OFFSET 0
    ) o
    WHERE l.depth < 64 AND o.origin IS NOT NULL
), contracted(version_id, job_id, contract_id, public_project_id) AS MATERIALIZED (
    SELECT j.result_version_id, j.id, c.id, r.public_project_id
    FROM build_requests r
    JOIN build_jobs j ON j.id = r.build_id
    JOIN m5_build_contracts c ON c.id = r.build_contract_id
    WHERE r.public_project_id = %s OR r.internal_project_id = %s
)
"""
_CONTRACT_SCOPE_FOR_VERSION_SQL = _CONTRACT_LINEAGE_SQL + """SELECT c.contract_json->'infrastructure', c.contract_json->'required_integrations',
       c.contract_json->'user_roles', c.contract_json->'defaults_applied', c.contract_json->>'prompt'
FROM lineage l
JOIN contracted b ON b.version_id = l.version_id
JOIN m5_build_contracts c ON c.id = b.contract_id
ORDER BY l.depth, b.job_id
LIMIT 1
"""
# Project memory (M2): the SAME lineage and the same winning row as the scope above, read for its keys -- the contract
# id and the PUBLIC project id of the contracted build_requests row (law 9: one walker, not a second).
_CONTRACT_KEYS_FOR_VERSION_SQL = _CONTRACT_LINEAGE_SQL + """SELECT b.contract_id, b.public_project_id
FROM lineage l
JOIN contracted b ON b.version_id = l.version_id
ORDER BY l.depth, b.job_id LIMIT 1
"""


def contract_scope_for_version(pool, *, project_id: str, version_id: str) -> dict | None:
    """Infrastructure and integrations of the contract behind a version, or
    None (the strict full acceptance floor applies). A lookup failure never
    weakens acceptance."""
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(_CONTRACT_SCOPE_FOR_VERSION_SQL, (version_id, project_id, project_id))
                row = cur.fetchone()
        if not row or row[0] is None:
            return None
        def _j(value):
            return json.loads(value) if isinstance(value, str) else value
        infrastructure, integrations = _j(row[0]), _j(row[1])
        scope = {'infrastructure': infrastructure or [], 'required_integrations': integrations or []}
        if len(row) > 4 and row[4] is not None:
            # Requirements-aware acceptance: the approved roles and text.
            scope.update(user_roles=_j(row[2]) or [], defaults=_j(row[3]) or [], prompt=row[4])
        return scope
    except Exception:
        logging.getLogger(__name__).exception('contract scope lookup failed; strict acceptance floor applies')
        return None


def contract_keys_for_version(pool, *, project_id: str, version_id: str) -> tuple[str | None, str | None]:
    """(public project id, build contract id) of the contracted build_requests row that `version_id` descends from, by the
    lineage of _CONTRACT_SCOPE_FOR_VERSION_SQL; (None, None) when no contracted build is reached. Raises on a database error
    (the caller records it): a lookup that failed is not "no contract"."""
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_CONTRACT_KEYS_FOR_VERSION_SQL, (version_id, project_id, project_id))
            row = cur.fetchone()
    return (row[1], row[0]) if row else (None, None)


def _project_memory_evidence(mode: str, pool, *, subject: str, internal_key: str, public_id: str | None = None,
                             contract_id: str | None = None, version_id: str | None = None) -> dict:
    """OMNI_PROJECT_MEMORY=record|inject (M2; inject is record until M3/M4): {'project_memory': {sha256, chars, sections,
    missing}} to merge into the evidence of a build or a change -- never the text. `off`: {} and no read at all. With
    `version_id` (a change) the public id and the contract come from the contracted request row the version's lineage
    reaches. Never raises: a failure is {'error': <class name>, 'missing': [...]} and one ERROR line with the class name."""
    if mode == 'off':
        return {}
    from .conversation.memory import MEMORY_SECTIONS, record_evidence
    try:
        if version_id is not None:
            if pool is None:
                raise LookupError('no database pool')
            public_id, contract_id = contract_keys_for_version(pool, project_id=internal_key, version_id=version_id)
        record = record_evidence(pool, internal_key=internal_key, public_id=public_id, contract_id=contract_id)
    except Exception as exc:
        record = {'error': type(exc).__name__, 'missing': list(MEMORY_SECTIONS)}
    if 'error' in record:
        logging.getLogger(__name__).error('PROJECT_MEMORY_RECORD_FAILED subject=%s error=%s', subject, record['error'])
    return {'project_memory': record}


def _modification_fix_marks_evidence(mode: str, *, modification_id: str, source_repository: dict, candidate_repository: dict,
                                     spec, acceptance_ids) -> dict:
    """M2: {'fix_marks': {'marks': [...], 'criteria': [...]}} for a change that produced a candidate, written into that
    change's own evidence_json; {} with the flag off. The fragments are the customer's code: the log line says how many,
    never what. Never raises (a failure is one ERROR line with the class name and no fix_marks)."""
    if mode == 'off':
        return {}
    try:
        from .conversation.memory import fix_marks
        marks = fix_marks(source_repository, candidate_repository)
        wanted = set(acceptance_ids or ())
        from .conversation.memory import FIX_CRITERIA_MAX, FIX_MARK_MAX_CHARS
        criteria = [a.text[:FIX_MARK_MAX_CHARS] for a in spec.acceptance if a.id in wanted][:FIX_CRITERIA_MAX]
        # The customer's own code and words: no key is ever stored (law 8, #836). memory.fix_marks already redacts each line in
        # its original case before lower-casing it; this is the second layer, and the only one for the criteria texts.
        from .secret_redaction import redact
        marks, criteria = [redact(m) for m in marks], [redact(c) for c in criteria]
    except Exception as exc:
        logging.getLogger(__name__).error('PROJECT_MEMORY_FIX_MARKS_FAILED id=%s error=%s', modification_id, type(exc).__name__)
        return {}
    logging.getLogger(__name__).info('PROJECT_MEMORY_FIX_MARKS id=%s marks=%d criteria=%d', modification_id, len(marks),
                                     len(criteria))
    return {'fix_marks': {'marks': marks, 'criteria': criteria}}


def execute_intake_interpretation(message: str) -> dict:
    """RQ entrypoint on the 'omni-intake' queue (intake-worker service).
    Disabled unless the worker has OMNI_INTAKE_MODEL=1 and a per-message
    OMNI_INTAKE_CALL_BUDGET_USD; see omni_prod.intake.worker_route."""
    from .intake.worker_route import execute
    return execute(message)
