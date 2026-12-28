from __future__ import annotations
import logging
from dataclasses import dataclass
from dataclasses import replace
from .product_spec import ProductSpec
from .change_policy import ChangeAssessment
from .autonomous_core import ExecutionReport, Executor
from .repository_patch import apply_patch
from .media_pipeline import move_creative_records
from .modifier_engine import repo_summary, run_free_repair
from .modification_diff import ModificationDiff, diff_modification
from . import shot_fix as SF
from .customer_files import change as CF
from .customer_files import site as CS
from .customer_files import FileError
from .secret_redaction import redact

_LOG = logging.getLogger(__name__)

# M4C/D/E: this module is the pure, testable core of M4 -- it never touches
# durable storage, never enqueues anything, and never mutates the accepted
# version. It takes (spec, repository, followup), returns a *candidate*
# (repository, spec, gate results, diff) or a reason nothing was produced.
# Promotion to "accepted" is a separate, explicit step
# (modification_repository.PostgresModificationRepository.accept()) that only
# a caller invokes -- never this engine.


@dataclass(frozen=True)
class GateResult:
    passed: bool
    blocking_gate: str | None  # 'verification' | 'quality' | 'security' | 'rights' | None
    detail: str | None
    quality: object | None
    security: object | None
    rights: object | None

    def to_dict(self) -> dict:
        return {
            'passed': self.passed,
            'blocking_gate': self.blocking_gate,
            'detail': self.detail,
            'quality': self.quality.to_dict() if self.quality is not None else None,
            'security': self.security.to_dict() if self.security is not None else None,
            'rights': self.rights.to_dict() if self.rights is not None else None,
        }


@dataclass(frozen=True)
class CandidateOutcome:
    # 'ready_for_review'  -- candidate built, all gates passed, awaiting ACCEPT/REJECT
    # 'failed'            -- candidate built but failed verification/quality/security/rights
    # 'needs_clarification' -- ambiguous followup; nothing built
    # 'change_request_not_supported' -- reserved for parity with ModifierEngine;
    #    CandidateModificationEngine itself never returns this (see class
    #    docstring), kept only so callers can pattern-match both engines'
    #    status vocabularies the same way.
    status: str
    assessment: ChangeAssessment
    source_repository: dict[str, str]
    source_spec: ProductSpec
    candidate_repository: dict[str, str]
    candidate_spec: ProductSpec
    repair_rounds: int
    report: ExecutionReport | None
    gates: GateResult | None
    diff: ModificationDiff | None
    billable: bool
    kind: str = 'change'          # 'shot_fix': an exact fix from the customer's screenshot (classified as a change_request)
    platform_moved: tuple[tuple[str, str], ...] = ()   # (old, new) paths this platform moved before the change; `diff` starts after it

    def to_evidence_dict(self) -> dict:
        """Durable evidence_json shape, matching worker_tasks.py's build
        evidence dict convention (gates + repair_rounds + verification)."""
        return {
            **({'kind': self.kind} if self.kind != 'change' else {}),
            'status': self.status,
            'classification': self.assessment.category,
            'classification_reason': self.assessment.reason,
            'billable': self.billable,
            'repair_rounds': self.repair_rounds,
            'verification': None if self.report is None else {
                'passed': self.report.passed,
                'failures': [
                    {'acceptance_id': f.acceptance_id, 'message': f.message, 'evidence': f.evidence}
                    for f in self.report.failures
                ],
                'build_log_tail': self.report.build_log[-4000:],
            },
            'gates': None if self.gates is None else self.gates.to_dict(),
            'diff': None if self.diff is None else self.diff.to_dict(),
            **({'platform_moved': dict(self.platform_moved)} if self.platform_moved else {}),
        }


class CandidateModificationEngine:
    """M4's "propose a candidate" engine.

    Composes only already-real, already-tested pieces:
      - `classifier` (ChangeClassifierAgent) / `ChangeAssessment` -- M4C intent
        routing, reused verbatim from the M4 foundation.
      - `modifier_engine.run_free_repair` -- the exact system_bug/
        missing_requirement loop `ModifierEngine.modify()` uses, extracted so
        it can be driven here with an assessment already computed once (see
        `run_free_repair`'s docstring for why classifying twice was rejected).
      - `evolver` (product_evolution.ProductEvolutionAgent) -- the new,
        dedicated change_request path M4C explicitly requires instead of
        forcing that category through RepairAgent.
      - `quality_fn` / `security_fn` / `rights_engine` -- the same three
        gates `worker_tasks.evaluate_release_gates` already applies to a
        *build*, applied here to a *candidate modification* (M4E). No new
        gate logic invented; same functions, same thresholds.
      - `modification_diff.diff_modification` -- the deterministic diff M4F
        asks for.

    `propose()` never writes anywhere and never touches `source_repository`
    in place (M4D: "never patch the current accepted version destructively").
    Its result is handed to a caller that decides what to persist -- in this
    codebase, `worker_tasks.execute_modification_job` (statically verified
    only here; see STATUS.md) writes the candidate as a new, unpromoted
    `ProjectVersion` + `ProductSpec` row and stores this outcome as the
    modification's evidence, exactly the way `_run_live_build_job` already
    stores a `AutonomousResult`'s evidence for a build.
    """

    def __init__(self, *, classifier, repairer, executor: Executor, evolver,
                 quality_fn, security_fn, rights_engine, min_quality: int = 80,
                 max_repair_rounds: int = 3, shot_records=None,
                 platform_files=None, customer_files=None, own_loader=None, user_id=None):
        if max_repair_rounds < 0:
            raise ValueError('max_repair_rounds cannot be negative')
        self.classifier = classifier
        self.repairer = repairer
        self.executor = executor
        self.evolver = evolver
        self.quality_fn = quality_fn
        self.security_fn = security_fn
        self.rights = rights_engine
        self.min_quality = min_quality
        self.max_repair_rounds = max_repair_rounds
        self.shot_records = shot_records      # (project id, fingerprint) -> the server's stored round record, or None
        # (candidate, spec) -> the candidate with the platform's own files (site_content/full_page.py), or None
        self.platform_files = platform_files
        # (the server mark's content) -> the files as the customer chose them now (site.Carried), None for none chosen
        self.customer_files = customer_files
        self.own_loader, self.user_id = own_loader, user_id      # own_pictures_change.py

    def _platform(self, repository: dict, spec) -> dict:
        return repository if self.platform_files is None else self.platform_files(repository, spec)

    def _evolve_and_verify(self, *, spec: ProductSpec, repository: dict[str, str],
                            followup: str) -> tuple[dict[str, str], ProductSpec, int, ExecutionReport]:
        new_spec, patch = self.evolver.evolve(spec=spec, repo_summary=repo_summary(repository), followup=followup)
        repo = self._platform(apply_patch(dict(repository), patch), new_spec)
        report = self.executor.execute(repository=repo, spec=new_spec)
        failures = [f.__dict__ for f in report.failures]
        rounds = 0
        # Same bounded, self-correcting shape as AutonomousProductEngine.build()
        # and run_free_repair() -- verify, and if it doesn't pass yet, hand the
        # real failures to RepairAgent against the *new* spec (the candidate's
        # spec, not the original) until it passes or the round budget runs out.
        while failures and rounds < self.max_repair_rounds:
            rounds += 1
            repair_patch = self.repairer.repair(spec=new_spec, repo_summary=repo_summary(repo), failures=failures)
            repo = self._platform(apply_patch(repo, repair_patch), new_spec)
            report = self.executor.execute(repository=repo, spec=new_spec)
            failures = [f.__dict__ for f in report.failures]
        return repo, new_spec, rounds, report

    def _evaluate_gates(self, *, report: ExecutionReport | None, spec: ProductSpec,
                         repository: dict[str, str], followup: str,
                         target_markets: tuple[str, ...], rights_evidence: tuple) -> GateResult:
        if report is None or not report.passed:
            return GateResult(False, 'verification', 'candidate did not pass sandbox verification', None, None, None)
        quality = self.quality_fn(spec=spec, repository=repository, minimum_score=self.min_quality)
        if not quality.passed:
            blockers = '; '.join(getattr(quality, 'blockers', ()) or ()) or 'no blocker detail'
            return GateResult(False, 'quality', f'quality score {quality.score} below minimum {quality.minimum_score} ({blockers})',
                               quality, None, None)
        security = self.security_fn(repository)
        if not security.passed:
            return GateResult(False, 'security', f'hostile repository scan: {len(security.findings)} finding(s)',
                               quality, security, None)
        # M4E: "rights/provenance gate". The closest analog to a build's
        # original user prompt is the followup text itself -- it is the new
        # natural-language input that could introduce a new rights-sensitive
        # reference (e.g. "add a Mario-style mascot"); the accepted source
        # repository already passed this gate once when it was built/accepted.
        rights = self.rights.assess(followup, target_markets=target_markets, evidence=rights_evidence)
        if not rights.publish_allowed:
            status = getattr(rights.status, 'value', rights.status)
            return GateResult(False, 'rights', f'rights status {status}: not releasable until rights evidence is added',
                               quality, security, rights)
        return GateResult(True, None, None, quality, security, rights)

    def _propose_exact(self, *, spec, repository, followup, target_markets, rights_evidence) -> CandidateOutcome:
        """Warehouse 124: a followup that REFERS to a fix a screenshot round stored (omni_prod/shot_fix) becomes a candidate by
        applying exactly that fix's blocks -- once each, all or none, on the stored version -- and then runs through the SAME
        verification, quality, security and rights gates as any other candidate. No model is asked here: the blocks were the
        model's answer, checked when the customer saw them, and checked again here against this repository.

        The edits never come from the followup (B1 of the review of ebd09fd: a followup is text a customer can type). They come
        from `shot_records(project id, fingerprint)`, the server's own record of the round, looked up by the caller by account,
        project and version. With no such lookup, with the flag off, with a mark that is not a reference, or with a record that
        fails the checks of the model's own answer, nothing is applied and the candidate says which: never a guess."""
        # K1 (review of 51591f5): the column modification_requests.classification allows only the four categories of the change
        # policy, so a screenshot fix IS a change_request; that it came from a screenshot is the reason's words and `kind`.
        # billable stays True: it is what settles the reservation, and the settlement is where the build's real provider cost is
        # recorded. What the customer pays is the credits the apply was admitted with, and in measure mode that is 0
        # (investor_app._apply_credits, the owner's decision of 2026-11-29).
        assessment = ChangeAssessment('change_request', 'exact edit blocks from the customer\'s screenshot (warehouse 124)', (), True)
        if SF.mode() == 'off':                                  # OMNI_SHOT_FIX off: the exact path does not exist (unknown value raises)
            return self._refused(assessment, spec, repository, 'not_connected: OMNI_SHOT_FIX is off on this host')
        try:
            ref = SF.ref_of(followup)
        except ValueError as exc:
            return self._refused(assessment, spec, repository, f'invalid_answer: {exc}')
        if ref is None or self.shot_records is None:
            return self._refused(assessment, spec, repository, 'invalid_answer: a shot-fix mark without a stored fix to apply')
        record = self.shot_records(*ref)
        if record is None:
            return self._refused(assessment, spec, repository, 'invalid_answer: the server holds no such fix for this account and version')
        try:
            fix = SF.verified_fix(record, repository, fingerprint=ref[1])
        except SF.ShotReadFailed as exc:
            return self._refused(assessment, spec, repository, f'{exc.code}: the stored fix no longer applies to this version'
                                 if exc.code == 'edit_not_applicable' else f'{exc.code}: {exc.detail[:200]}')
        candidate = self._platform({**repository, **{path: fix.new_work[path] for path in fix.paths}}, spec)
        report = self.executor.execute(repository=candidate, spec=spec)
        gates = self._evaluate_gates(report=report, spec=spec, repository=candidate, followup=followup,
                                     target_markets=target_markets, rights_evidence=rights_evidence)
        diff = diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=spec)
        status = 'ready_for_review' if gates.passed and candidate != dict(repository) else 'failed'
        # I-a: a fix the platform proposed and its own gates then rejected is not billed, as the other platform-side failures
        if status != 'ready_for_review':
            assessment = ChangeAssessment(assessment.category, assessment.reason, (), False)
        return CandidateOutcome(status, assessment, repository, spec, candidate, spec, 0, report, gates, diff, assessment.billable,
                                'shot_fix')

    @staticmethod
    def _refused(assessment, spec, repository, why: str) -> CandidateOutcome:
        """Nothing was applied and nothing is billed. The gate's detail is a CODE (`shot_fix:<code>`) that the routes word for the
        customer in their language; the internal reason (a path, a text of an error) goes to the server's log only (N3)."""
        code, _, internal = why.partition(': ')
        _LOG.warning('SHOT_FIX_REFUSED code=%s detail=%s', code, redact(internal)[:300])
        gates = GateResult(False, 'verification', f'shot_fix:{code}', None, None, None)
        return CandidateOutcome('failed', ChangeAssessment(assessment.category, assessment.reason, (), False), repository, spec,
                                dict(repository), spec, 0, None, gates, None, False, 'shot_fix')

    def propose(self, *, spec: ProductSpec, repository: dict[str, str], followup: str,
                target_markets: tuple[str, ...] = ('US', 'EU', 'IL'), rights_evidence: tuple = ()) -> CandidateOutcome:
        if not followup.strip():
            raise ValueError('followup cannot be empty')
        if not repository:
            raise ValueError('repository cannot be empty -- nothing to modify')
        current = move_creative_records(repository)     # once, before anything is checked or repaired
        moved = tuple((old, new) for old in sorted(set(repository) - set(current))
                      for new in sorted(set(current) - set(repository)) if current[new] == repository[old]
                      and new.rsplit('/', 1)[-1].endswith(old.rsplit('/', 1)[-1]))
        outcome = self._propose(spec=spec, repository=current, followup=followup,
                                target_markets=target_markets, rights_evidence=rights_evidence)
        return replace(outcome, platform_moved=moved) if moved else outcome

    def _files_refused(self, assessment, spec, repository, code: str) -> CandidateOutcome:
        gates = GateResult(False, 'verification', f'customer_files:{code}', None, None, None)
        return CandidateOutcome('failed', ChangeAssessment(assessment.category, assessment.reason, (), False), repository,
                                spec, dict(repository), spec, 0, None, gates, None, False, 'customer_files')

    def _propose_files(self, *, spec, repository, followup, target_markets, rights_evidence) -> CandidateOutcome:
        """The customer's files put in the site as they chose them, or taken out of it: by code, no model, never billed."""
        assessment = ChangeAssessment('change_request', "the customer's own files placed by the platform", (), False)
        if self.customer_files is None:
            return self._files_refused(assessment, spec, repository, 'no_loader')
        try:
            carried = self.customer_files(CF.ref_of(followup))
        except (FileError, ValueError) as exc:
            _LOG.warning('CUSTOMER_FILES_REFUSED %s', redact(str(exc))[:300])
            return self._files_refused(assessment, spec, repository, getattr(exc, 'code', 'unreadable'))
        base = CS.Carried({}, []).remove(repository)
        candidate = carried.place(base) if carried else base
        if carried and not any(path in candidate for path in carried.files):
            return self._files_refused(assessment, spec, repository, carried.reason or 'no_page')
        if candidate == dict(repository):
            return self._files_refused(assessment, spec, repository, 'nothing_to_change')
        report = self.executor.execute(repository=base, spec=spec)        # the checks judge the site without the files
        gates = self._evaluate_gates(report=report, spec=spec, repository=base, followup=CF.words_of(followup),
                                     target_markets=target_markets, rights_evidence=rights_evidence)
        diff = diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=spec)
        return CandidateOutcome('ready_for_review' if gates.passed else 'failed', assessment, repository, spec, candidate,
                                spec, 0, report, gates, diff, False, 'customer_files')

    def _around_files(self, *, spec, repository, followup, target_markets, rights_evidence) -> CandidateOutcome:
        """A change of a version that carries the customer's files, or a message that asks for them and for more: the
        model and the checks get the site without them; code puts them back (or in). No model reads their text."""
        new = CF.carries_mark(followup)
        if new:
            carried, failed = None, None if self.customer_files else 'no_loader'
            try:
                carried = self.customer_files(CF.ref_of(followup)) if self.customer_files else None
            except (FileError, ValueError) as exc:
                _LOG.warning('CUSTOMER_FILES_REFUSED %s', redact(str(exc))[:300])
                failed = getattr(exc, 'code', 'unreadable')
            assessment = ChangeAssessment('change_request', "the customer's own files", (), False)
            if failed:
                return self._files_refused(assessment, spec, repository, failed)
            # None: nothing is chosen any more, so the change runs on the site without files and stays without them
            place, plain = carried.place if carried else dict, CF.without_files(repository)
            words = (CF.words_of(followup) + "\n\n[The customer's own files are added to the page by the platform; do not "
                     'add, link or describe them.]')
        else:
            kept = CF.Kept(repository)
            place, plain, words = kept.place, kept.remove(repository), followup
        outcome = self._propose(spec=spec, repository=plain, followup=words, target_markets=target_markets,
                                rights_evidence=rights_evidence, files_done=True)
        if outcome.status == 'failed' or outcome.candidate_repository == plain and not new:
            return replace(outcome, source_repository=repository, candidate_repository=dict(repository))
        try:
            candidate = place(outcome.candidate_repository)
        except FileError as exc:
            return self._files_refused(outcome.assessment, spec, repository, exc.code)
        return replace(outcome, source_repository=repository, candidate_repository=candidate,
                       diff=None if outcome.diff is None else diff_modification(
                           old_repository=repository, new_repository=candidate, old_spec=spec,
                           new_spec=outcome.candidate_spec))

    def _propose_own(self, *, spec, repository, followup, target_markets, rights_evidence) -> CandidateOutcome:
        """The customer's own pictures at the places they named (own_pictures_change.py). Pictures only: the platform
        changes those parts and no model is asked; anything more runs the normal change with the pictures put in place
        after every candidate. Both are checked at their places."""
        from . import own_pictures as OP, own_pictures_change as OC, own_pictures_page as PG
        assessment = ChangeAssessment('change_request', 'the customer\'s own pictures at the places they named', (), True)
        if not OP.enabled(self.user_id):
            return self._refused_own(assessment, spec, repository, 'switched_off')
        if self.own_loader is None:
            return self._refused_own(assessment, spec, repository, 'no_loader')
        try:
            ref = OC.ref_of(followup)
            items = OC.pictures(ref, self.own_loader)
            if ref.get('plain'):
                candidate, missing = PG.apply(dict(repository), items)
                if missing:
                    return self._refused_own(assessment, spec, repository, 'place_missing')
        except PG.PlaceError as exc:
            return self._refused_own(assessment, spec, repository, exc.code)
        except (ValueError, KeyError) as exc:       # KeyError: the picture is not this account's, or is gone
            _LOG.warning('OWN_PICTURE_REFUSED %s', redact(str(exc))[:300])
            return self._refused_own(assessment, spec, repository, 'invalid')
        chain, platform = self.executor, self.platform_files
        self.executor = PG.PicturesExecutor(chain, items)
        try:
            if ref.get('plain'):
                new_spec, rounds, report = spec, 0, self.executor.execute(repository=candidate, spec=spec)
                assessment = ChangeAssessment(assessment.category, assessment.reason, (), False)      # no model: not billed
            else:
                def placed(repo, repo_spec):
                    repo = repo if platform is None else platform(repo, repo_spec)
                    out, _ = PG.apply(repo, items)
                    return out if platform is None else platform(out, repo_spec)
                self.platform_files = placed
                candidate, new_spec, rounds, report = self._evolve_and_verify(
                    spec=spec, repository=repository, followup=OC.instruction(followup, items))
        finally:
            self.executor, self.platform_files = chain, platform
        gates = self._evaluate_gates(report=report, spec=new_spec, repository=candidate, followup=OC.words_of(followup),
                                     target_markets=target_markets, rights_evidence=rights_evidence)
        diff = diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=new_spec)
        status = 'ready_for_review' if gates.passed and candidate != dict(repository) else 'failed'
        return CandidateOutcome(status, assessment, repository, spec, candidate, new_spec, rounds, report, gates, diff,
                                assessment.billable, 'own_picture' if ref.get('plain') else 'change')

    @staticmethod
    def _refused_own(assessment, spec, repository, code: str) -> CandidateOutcome:
        """Nothing was applied and nothing is billed; the routes word the code in the customer's language."""
        _LOG.warning('OWN_PICTURE_REFUSED code=%s', code)
        gates = GateResult(False, 'verification', f'own_picture:{code}', None, None, None)
        return CandidateOutcome('failed', ChangeAssessment(assessment.category, assessment.reason, (), False), repository,
                                spec, dict(repository), spec, 0, None, gates, None, False, 'own_picture')

    def _propose(self, *, spec: ProductSpec, repository: dict[str, str], followup: str,
                 target_markets: tuple[str, ...], rights_evidence: tuple, files_done: bool = False) -> CandidateOutcome:
        if not files_done and (CF.carries_mark(followup) or CF.carries_files(repository)):
            given = dict(spec=spec, repository=repository, followup=followup, target_markets=target_markets,
                         rights_evidence=rights_evidence)
            from .own_pictures_change import carries_mark as own_mark
            if CF.carries_mark(followup) and not own_mark(followup) and CF.is_plain_mark(followup):
                return self._propose_files(**given)
            return self._around_files(**given)
        if SF.carries_mark(followup):                 # the mark is the server's: any text that holds it takes the exact path
            return self._propose_exact(spec=spec, repository=repository, followup=followup,        # or is refused there
                                       target_markets=target_markets, rights_evidence=rights_evidence)

        from .own_pictures_change import carries_mark as own_mark
        if own_mark(followup):
            return self._propose_own(spec=spec, repository=repository, followup=followup, target_markets=target_markets,
                                     rights_evidence=rights_evidence)

        assessment = self.classifier.classify(spec=spec, followup=followup)

        if assessment.category == 'ambiguous':
            return CandidateOutcome('needs_clarification', assessment, repository, spec,
                                     dict(repository), spec, 0, None, None, None, assessment.billable)

        if assessment.category == 'change_request':
            candidate_repo, candidate_spec, rounds, report = self._evolve_and_verify(
                spec=spec, repository=repository, followup=followup)
        else:
            candidate_repo, rounds, report, _stop_reason = run_free_repair(
                spec=spec, repository=repository, assessment=assessment, followup=followup,
                repairer=self.repairer, executor=self.executor, max_repair_rounds=self.max_repair_rounds,
                platform_files=self.platform_files,
            )
            # M4B: free repair fixes the *implementation* of an existing,
            # already-accepted requirement; it never changes what the product
            # is contracted to do. Only change_request may produce a new spec.
            candidate_spec = spec

        gates = self._evaluate_gates(
            report=report, spec=candidate_spec, repository=candidate_repo, followup=followup,
            target_markets=target_markets, rights_evidence=rights_evidence,
        )
        diff = diff_modification(old_repository=repository, new_repository=candidate_repo,
                                  old_spec=spec, new_spec=candidate_spec)
        # Brain 2 blocker (2026-11-02): a free repair whose candidate is the unchanged original (every repair was
        # discarded) is not a candidate to review, whatever its report says.
        unchanged = assessment.category != 'change_request' and candidate_repo == dict(repository)
        status = 'ready_for_review' if gates.passed and not unchanged else 'failed'
        return CandidateOutcome(status, assessment, repository, spec, candidate_repo, candidate_spec,
                                 rounds, report, gates, diff, assessment.billable)
