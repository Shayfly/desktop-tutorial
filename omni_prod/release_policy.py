"""Release policy: READY only when every mandatory check PASSED (directive
Production Assurance v2 §4/§5, issue #6 P1 "policy engine").

The verification chain is built from wrappers that may *skip* a check (no
runner, flag off, browser unavailable, plan missing, review rounds exhausted);
a skipped check used to look exactly like a passed one. This module turns the
build's evidence into a schema-versioned QualityReport where every check has

  status     PASS | FAIL | NOT_RUN | UNKNOWN | NOT_APPLICABLE | NO_CHECKS
  required   mandatory checks block READY unless PASS (NOT_RUN/UNKNOWN block too)
  verifier   who decided: platform:<module> (deterministic, platform-owned) or
             model:<name>; `independent` is False when the verifier is the
             model that wrote the code
  severity   critical | high | medium | low

No weighted score can override a mandatory check. The report is bound to the
digest of the exact repository that was checked (`artifact_sha256`).
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

SCHEMA = 'quality-report/1'
POLICY_VERSION = 'release-policy/1'

PASS, FAIL, NOT_RUN, UNKNOWN, NA = 'PASS', 'FAIL', 'NOT_RUN', 'UNKNOWN', 'NOT_APPLICABLE'
NO_CHECKS = 'NO_CHECKS'   # the check ran and executed zero tests (audit 2026-11-02 finding 14); never PASS

# Stage order of the build (directive §2): used for display and stage rows.
STAGES = ('requirements', 'plan', 'files', 'dependencies', 'build', 'tests', 'repair', 'preview', 'acceptance',
          'visual', 'quality', 'security', 'review', 'rights', 'capabilities', 'release')


@dataclass(frozen=True)
class Check:
    stage: str
    check: str
    status: str
    required: bool
    verifier: str
    independent: bool
    severity: str = 'high'
    detail: str = ''

    @property
    def blocks(self) -> bool:
        return self.required and self.status != PASS and self.status != NA


@dataclass
class QualityReport:
    build_id: str
    artifact_sha256: str
    product_family: str
    checks: list[Check] = field(default_factory=list)
    schema: str = SCHEMA
    policy_version: str = POLICY_VERSION

    @property
    def blocking(self) -> list[Check]:
        return [c for c in self.checks if c.blocks]

    @property
    def not_run(self) -> list[dict]:
        """Warehouse 104 (owner, 2026-11-15): every check that did not judge this repository -- NOT_RUN, UNKNOWN,
        NO_CHECKS -- as an explicit list, required and advisory alike. A build that died in its tests names the
        preview, the behaviour, the browser, the layout and the review it never reached, instead of hiding them in a
        count or behind "did not pass or did not run"."""
        return [{'stage': c.stage, 'check': c.check, 'status': c.status, 'required': c.required, 'reason': c.detail}
                for c in self.checks if c.status in (NOT_RUN, UNKNOWN, NO_CHECKS)]

    @property
    def decision(self) -> str:
        return 'READY' if not self.blocking else 'FAILED'

    def coverage(self) -> dict:
        out = {s: 0 for s in (PASS, FAIL, NOT_RUN, UNKNOWN, NA, NO_CHECKS)}
        for c in self.checks:
            out[c.status] = out.get(c.status, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {'schema': self.schema, 'policy_version': self.policy_version, 'build_id': self.build_id,
                'artifact_sha256': self.artifact_sha256, 'product_family': self.product_family,
                'decision': self.decision, 'coverage': self.coverage(),
                'blocking': [f'{c.stage}/{c.check}: {c.status}' for c in self.blocking],
                'not_run': self.not_run,
                'checks': [asdict(c) for c in self.checks]}


def _status_from(value) -> str:
    if value is None:
        return NOT_RUN
    v = str(value).lower()
    if v in ('pass', 'passed', 'ok', 'verified', 'true'):
        return PASS
    if v in ('fail', 'failed', 'error', 'false'):
        return FAIL
    if v in ('not_run', 'unavailable', 'skipped', 'disabled'):
        return NOT_RUN
    return UNKNOWN


_STAGE_ID_SUFFIXES = ('_UNVERIFIED', '_NO_CHECKS', '_EXCEPTION', '_unspecified')     # verification_verdict, verification_group


def _layer_of(check_id: str) -> str:
    for suffix in _STAGE_ID_SUFFIXES:
        if check_id.endswith(suffix):
            return check_id[:-len(suffix)]
    return check_id


def kept_failing_ids(result) -> set[str]:
    """The checks the kept version fails: its full failure list (AutonomousResult.full_failures), else its report's.
    A check named in the post-build group's ALSO_FAILING line fails; the line itself is not a check
    (bld_cb2d1b90a90f430c98603d14f8afa1a8: VISUAL, named only there, was a non-required row, and the line's own id
    made the sandbox tests row read FAIL)."""
    from .autonomous_core import SUMMARY_FAILURE_ID
    from .verification_group import summarised_ids
    failures = list(getattr(result, 'full_failures', ()) or ()) or list(getattr(result.report, 'failures', ()) or ())
    ids: set[str] = set()
    for f in failures:
        aid = getattr(f, 'acceptance_id', '')
        if aid == SUMMARY_FAILURE_ID:
            ids.update(summarised_ids(getattr(f, 'message', '')))
        else:
            ids.add(aid)
    return ids


def build_report(*, build_id: str, artifact_sha256: str, result, evidence: dict, quality, security, rights,
                 author_models: set[str] | None = None) -> QualityReport:
    """QualityReport for an async web build from what the chain recorded.

    `result.report.passed` is the outcome of the whole chain; the per-executor
    evidence tells which checks actually ran. Every product the platform builds
    today is a web product (preview contract required), so the web family's
    mandatory set applies."""
    ev = evidence or {}
    chain_passed = bool(result.report.passed and result.status == 'ready')
    failing_ids = kept_failing_ids(result)
    r = QualityReport(build_id=build_id, artifact_sha256=artifact_sha256, product_family='web_saas')
    add = r.checks.append
    authors = author_models or set()

    pre_sandbox = {'CONSISTENCY', 'UNSUPPORTED_DEPENDENCY'}
    after_tests = {'PREVIEW', 'BEHAVIOR', 'BROWSER', 'VISUAL', 'QUALITY', 'REVIEW'}

    executed = getattr(result.report, 'tests_executed', None)

    def tests_status() -> str:
        # Chain order: consistency/dependencies -> sandbox tests -> preview ->
        # behaviour -> browser -> quality -> review.
        # Audit 2026-11-02 finding 14: PASS is no longer inferred from a passed chain. It needs the sandbox's own count
        # of tests that EXECUTED: 0 -> NO_CHECKS (its own status, never PASS), unknown -> UNKNOWN.
        if failing_ids & pre_sandbox:
            return NOT_RUN
        # a stage's own "could not run" ids (BEHAVIOR_UNVERIFIED, VISUAL_EXCEPTION...) belong to that stage, not to the tests
        if {_layer_of(i) for i in failing_ids} - after_tests:
            return FAIL
        if not chain_passed and not failing_ids:
            return UNKNOWN
        if executed is None:
            return UNKNOWN
        return PASS if executed > 0 else NO_CHECKS

    spec = getattr(result, 'spec', None)
    acceptance = list(getattr(spec, 'acceptance', ()) or ())
    add(Check('requirements', 'acceptance_criteria_defined', PASS if acceptance else FAIL, True,
              'platform:release_policy', True, 'critical',
              f'{len(acceptance)} acceptance criteria' if acceptance else 'the spec has no acceptance criteria'))

    cons = ev.get('consistency_gate')
    if cons is None:
        add(Check('files', 'cross_file_consistency', NOT_RUN, True, 'platform:consistency_gate', True, 'high',
                  'consistency gate did not run (disabled)'))
    else:
        last = cons.get('last') or {}
        add(Check('files', 'cross_file_consistency', PASS if last.get('passed') else FAIL, True,
                  'platform:consistency_gate', True, 'high',
                  f"{len(last.get('blocking') or [])} blocking, {len(last.get('advisories') or [])} advisories"))

    if 'UNSUPPORTED_DEPENDENCY' in failing_ids:
        dep = FAIL
    elif chain_passed or (failing_ids and not failing_ids & {'CONSISTENCY'}):
        dep = PASS   # the allowlist runs before the sandbox; a later failure means it passed
    else:
        dep = NOT_RUN if 'CONSISTENCY' in failing_ids else UNKNOWN
    add(Check('dependencies', 'dependency_allowlist', dep, True, 'platform:dependency_policy', True, 'high'))
    # a game's test is written by the platform (game_kit.builder _TEST) and checks the builder's output; the model writes only the
    # game's definition (review of #646, S-D). The row stays required: whether a game wants its own required set is G7/G8's question.
    is_game = ((ev.get('behavior_acceptance') or {}).get('last') or {}).get('source') == 'game_probe'
    add(Check('tests', 'sandbox_build_and_tests', tests_status(),
              True, 'platform:sandbox (platform-written test of the builder\'s output)' if is_game else 'platform:sandbox (model-written tests)',
              False, 'high',
              'the platform wrote the test and the verify command; they check the output of the game builder, not model-written code'
              if is_game else 'tests and verify commands were written by the generating model'))

    smoke = (ev.get('preview_smoke') or {}).get('status')
    add(Check('preview', 'preview_starts', FAIL if 'PREVIEW' in failing_ids else _status_from(smoke),
              True, 'platform:preview_smoke', True, 'critical'))

    beh = (ev.get('behavior_acceptance') or {}).get('last') or {}
    beh_status = FAIL if 'BEHAVIOR' in failing_ids else _status_from(beh.get('status'))
    add(Check('acceptance', 'behavioural_acceptance', beh_status, True,
              'platform:game_probe (the game is played in a real browser)' if is_game
              else 'platform:behavior_acceptance (model-written steps, platform floor)', True, 'critical',
              str(beh.get('summary') or '')[:300]))

    approved = ev.get('approved_acceptance')
    if approved is not None:
        # ADWv1 G3: the customer-approved criteria are the test basis of a
        # plan-governed build. Each must be in the spec AND covered by a
        # passing behavioural step; not run is not a pass.
        from .planning.contracts import judged_outside_http
        outside = {f"APPROVED-{a.get('id')}": (judged_outside_http(a)[1], f"APPROVED-{a.get('covers')}")
                   for a in approved.get('criteria') or [] if judged_outside_http(a)[0]}      # judged after the visual rows, below
        bound = list(approved.get('ids') or [])
        ids = [i for i in bound if i not in outside]
        held = {getattr(a, 'id', None) for a in (*acceptance, *(getattr(spec, 'requirements', ()) or ()))}
        # the build's own evidence keeps the steps, not the runner's list of covered ids (behavior_acceptance.last_report)
        covered = set(beh.get('covered_acceptance_ids') or []) | {
            str(i) for c in beh.get('checks') or [] if isinstance(c, dict) and c.get('passed') is True
            for i in c.get('acceptance_ids') or []}
        not_in_spec = [i for i in bound if outside.get(i, (None, i))[1] not in held]
        missing = [i for i in ids if i not in covered]
        if not bound:
            ap_status, ap_detail = FAIL, 'no approved acceptance criteria were bound'
        elif not_in_spec:
            ap_status, ap_detail = FAIL, 'approved criteria missing from the spec: ' + ','.join(not_in_spec)
        elif not beh:
            ap_status, ap_detail = NOT_RUN, 'behavioural acceptance did not run'
        elif missing:
            ap_status, ap_detail = FAIL, 'approved criteria without a passing step: ' + ','.join(missing)
        else:
            ap_status, ap_detail = PASS, f'{len(ids)} approved criteria covered by passing steps'
        add(Check('acceptance', 'approved_criteria_covered', ap_status, True, 'platform:release_policy', True,
                  'critical', ap_detail[:300]))

    probe = ev.get('browser_check') or {}
    add(Check('visual', 'browser_flow', FAIL if 'BROWSER' in failing_ids else _status_from(probe.get('status')),
              True, 'platform:game_probe' if is_game else 'platform:browser_probe', True, 'high', str(probe.get('reason') or '')[:300]))

    flow = ev.get('click_flow')
    if isinstance(flow, dict) and flow.get('mode') == 'not_applicable':
        # a game: no link, anchor or form to click; its canvas and touch buttons are played by game_probe (review of #646, S-C)
        add(Check('visual', 'click_through_actions', NA, False, 'platform:click_flow', True, 'high',
                  'a game has no page actions to click; game_probe plays it'))
    elif isinstance(flow, dict) and flow.get('mode') not in (None, 'off'):
        # Warehouse 148 (FLOW): every promised action was clicked in a browser. A gate that warns does not block (its
        # calibration is the point); one that blocks does. A check that clicked only some actions is NOT_RUN, never PASS.
        last = flow.get('last') or {}
        flow_status = {'pass': PASS, 'fail': FAIL, 'partial': NOT_RUN}.get(last.get('status'), NOT_RUN)
        if last.get('status') == 'partial':
            flow_detail = f"{len(last.get('not_run') or [])} action(s) not clicked: " + '; '.join(
                str(n.get('why')) for n in (last.get('not_run') or [])[:2])
        elif last.get('status') == 'fail':
            flow_detail = f"{last.get('findings_total', len(last.get('findings') or []))} action(s) do nothing or lead nowhere"
        else:
            flow_detail = str(last.get('reason') or ('' if last else 'the click-through did not run'))
        add(Check('visual', 'click_through_actions', flow_status, flow.get('mode') == 'block', 'platform:click_flow', True,
                  'high', flow_detail[:300]))

    vis = ev.get('visual_qa') or {}
    vstat = {'PASS': PASS, 'FINDINGS': FAIL, 'FAIL': FAIL, 'NOT_RUN': NOT_RUN}.get(vis.get('status'), NOT_RUN)
    counts = {}
    for vp in (vis.get('viewports') or {}).values():
        for k, n in (vp.get('counts') or {}).items():
            counts[k] = counts.get(k, 0) + n
    # The executor applies the configured enforced rule set. Its VISUAL
    # failure is authoritative even if detail evidence is absent or stale.
    # Other findings (e.g. advisory contrast/labels) must remain advisory.
    enforced_visual_failure = 'VISUAL' in failing_ids
    if enforced_visual_failure:
        vstat = FAIL
    add(Check('visual', 'visual_layout_desktop_mobile', vstat, enforced_visual_failure, 'platform:visual_qa', True, 'medium',
              ', '.join(f'{k} {n}' for k, n in sorted(counts.items()))[:300] or str(vis.get('reason') or '')))

    # Warehouse 150: the right-to-left measurement of a Hebrew or Arabic page (omni_prod/rtl_verify). It is a check of
    # the build only when the gate ran in this build's mode (evidence 'rtl_verify'); calibrating it warns (not
    # required), block makes it required, and a run that could not judge is NOT_RUN -- never PASS, said in not_run.
    rtl = ev.get('rtl_verify')
    if isinstance(rtl, dict) and rtl.get('mode') in ('warn', 'block'):
        last = rtl.get('last') or {}
        rstat = {'pass': PASS, 'fail': FAIL, 'NOT_APPLICABLE': NA}.get(last.get('status'), NOT_RUN)
        found = [f"{f.get('kind')}" for f in (last.get('findings') or [])]
        add(Check('visual', 'rtl_verification', rstat, rtl['mode'] == 'block', 'platform:rtl_verify', True, 'medium',
                  (', '.join(sorted(set(found))) or str(last.get('reason') or last.get('status') or 'did not run'))[:300]))

    if approved is not None and outside:
        # Never required: a row that blocks blocks by itself, and a criterion nothing measures is said, not failed.
        rows = {c.check: c.status for c in r.checks}
        judged = {i: (rows.get(row, NOT_RUN) if row else NOT_RUN, row) for i, (row, _) in outside.items()}
        judged = {i: (NOT_RUN if st == NA else st, row) for i, (st, row) in judged.items()}
        found = {st for st, _ in judged.values()}
        add(Check('acceptance', 'approved_criteria_outside_http', FAIL if FAIL in found else PASS if found == {PASS} else NOT_RUN,
                  False, 'platform:release_policy', True, 'medium', '; '.join(
                      f'{i}: {row} {st}' if row else f'{i}: not checked, no check of the platform measures it'
                      for i, (st, row) in judged.items())[:300]))

    add(Check('quality', 'quality_score', PASS if quality.passed else FAIL, True, 'platform:quality_gate', True,
              'medium', f'score {getattr(quality, "score", "?")}/{getattr(quality, "minimum_score", "?")}'))
    add(Check('security', 'static_security_scan', PASS if security.passed else FAIL, True,
              'platform:security_testing', True, 'critical'))

    reviews = ev.get('product_review') or []
    if not reviews:
        add(Check('review', 'qa_review', NOT_RUN, False, 'model:reviewer', False, 'medium', 'no review ran'))
    else:
        last_review = reviews[-1]
        reviewer = str(last_review.get('model') or last_review.get('reviewer') or 'unavailable')
        unresolved = int(last_review.get('blocking') or 0)
        # Blocking findings left after the enforced rounds are a failure,
        # not a pass (audit 2026-10-10: they used to pass silently).
        add(Check('review', 'qa_review_blocking_findings', PASS if unresolved == 0 else FAIL, True,
                  f'model:{reviewer}' if reviewer != 'unavailable' else 'platform:static_review', True, 'high',
                  f'{unresolved} unresolved blocking finding(s) after {len(reviews)} review round(s)'))
        add(Check('review', 'reviewer_independent_of_author',
                  PASS if reviewer not in authors and reviewer != 'unavailable' else NOT_RUN, False,
                  'platform:release_policy', True, 'medium',
                  f'reviewer {reviewer}; authors {sorted(authors)}'))

    add(Check('rights', 'rights_clear', PASS if rights.publish_allowed else FAIL, True, 'platform:rights_ip', True,
              'medium'))
    if is_game:
        r.product_family = 'game'      # the behaviour evidence's source says it (review of #646, N3)
    # A failed chain is never READY (review of #646, B1). A stage's own "could not run" id (VISUAL_UNVERIFIED, REVIEW_EXCEPTION,
    # BEHAVIOR_UNVERIFIED, a game's probe id...) belongs to that stage and leaves the tests row honest; but its row may be advisory
    # (visual, review), so nothing above would block. The chain's own verdict is then a required row of its own.
    if not chain_passed and not r.blocking:
        named = ', '.join(sorted(failing_ids)) or f'status {getattr(result, "status", "?")}'
        add(Check('release', 'verification_chain_passed', FAIL, True, 'platform:release_policy', True, 'critical',
                  f'the verification chain did not pass: {named}'[:300]))
    return r


def enforcement_mode() -> str:
    """`enforce` blocks READY on a failed policy; `shadow` records only.
    Shadow is refused for staging/production environments."""
    mode = os.getenv('OMNI_RELEASE_POLICY', 'enforce').strip().lower()
    if os.getenv('OMNI_ENV', '').strip().lower() in ('staging', 'production'):
        return 'enforce'
    return mode if mode in ('enforce', 'shadow') else 'enforce'


def explain(report: QualityReport) -> str:
    parts = [f'{c.stage}/{c.check} {c.status}' + (f' ({c.detail})' if c.detail else '') for c in report.blocking]
    return ('release policy: mandatory checks not passed: ' + '; '.join(parts))[:2000]


_STAGE_SQL = (
    'INSERT INTO build_stage_results (build_id, job_kind, tenant_key, stage, check_key, status, required, verifier, '
    'independent, severity, detail, artifact_sha256, policy_version, report_schema, decision, source_commit, environment) '
    'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) '
    'ON CONFLICT (build_id, artifact_sha256, policy_version, check_key) DO NOTHING')


def persist(pool, report: QualityReport, *, tenant_key: str | None = None, job_kind: str = 'build') -> int:
    """Store every check of the report as an immutable stage row (migration
    035). Idempotent per (build, artifact digest, policy version, check).
    Details are short and contain no repository content or secrets."""
    commit = (os.getenv('OMNI_SOURCE_COMMIT') or '')[:40] or None
    env = (os.getenv('OMNI_ENV') or '')[:40] or None
    rows = [(report.build_id, job_kind, tenant_key, c.stage, c.check, c.status, c.required, c.verifier[:120],
             c.independent, c.severity, c.detail[:1000], report.artifact_sha256, report.policy_version, report.schema,
             report.decision, commit, env) for c in report.checks]
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(_STAGE_SQL, rows)
    return len(rows)
